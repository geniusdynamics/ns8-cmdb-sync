*** Settings ***
Library    SSHLibrary
Library    Collections
Suite Teardown    Stop test fixtures

*** Variables ***
${APP_TOKEN}        ci-app-token-42
${USER_TOKEN}       ci-user-token-42
${MOCK_PORT}        18400
${MOCK_STATE}       /root/cmdb-sync-glpi-state.json
${MOCK_SCRIPT}      /root/cmdb_sync_mock_glpi.py
${GLPI_URL}         http://127.0.0.1:${MOCK_PORT}

*** Keywords ***
Run action
    [Arguments]    ${action}    ${data}={}
    ${output}  ${rc} =    Execute Command    api-cli run module/${module_id}/${action} --data '${data}'
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}  0    ${action} failed: ${output}
    ${result} =    Evaluate    json.loads($output)    modules=json
    RETURN    ${result}

Action fails
    [Arguments]    ${action}    ${data}
    ${output}  ${rc} =    Execute Command    api-cli run module/${module_id}/${action} --data '${data}'
    ...    return_rc=True
    Should Not Be Equal As Integers    ${rc}  0    ${action} unexpectedly succeeded: ${output}
    RETURN    ${output}

Configure
    [Arguments]    ${data}
    ${result} =    Run action    configure-module    ${data}
    RETURN    ${result}

Config JSON
    [Arguments]    ${enabled}    ${app_token}    ${user_token}    ${url}=${GLPI_URL}
    ${payload} =    Set Variable    {"enabled":${enabled},"sync_cluster":true,"sync_mode":"all","enabled_sources":[],"destination":{"driver":"glpi","url":"${url}","verify_ssl":true,"create_tickets":true,"renewal_days":30,"glpi":{"app_token":"${app_token}","user_token":"${user_token}"}}}
    RETURN    ${payload}

Mock GLPI is healthy
    ${output}  ${rc} =    Execute Command    curl -fsS --max-time 5 http://127.0.0.1:${MOCK_PORT}/health
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}  0    ${output}

Mock GLPI state
    ${output}  ${rc} =    Execute Command    cat ${MOCK_STATE}
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}  0    ${output}
    ${state} =    Evaluate    json.loads($output)    modules=json
    RETURN    ${state}

Module state
    [Arguments]    ${command}
    ${output}  ${rc} =    Execute Command    runagent -m ${module_id} ${command}
    ...    return_rc=True
    RETURN    ${output}    ${rc}

Stop test fixtures
    Run Keyword And Ignore Error    Execute Command    systemctl stop cmdb-ci-glpi
    Run Keyword And Ignore Error    Execute Command    rm -f ${MOCK_STATE}

*** Test Cases ***
Check if cmdb-sync is installed correctly
    ${output}  ${rc} =    Execute Command    add-module ${IMAGE_URL} 1
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}  0    ${output}
    &{output} =    Evaluate    ${output}
    Set Suite Variable    ${module_id}    ${output.module_id}
    Put File    ${CURDIR}/mock_glpi.py    ${MOCK_SCRIPT}
    Execute Command    systemd-run --unit=cmdb-ci-glpi python3 ${MOCK_SCRIPT} serve ${MOCK_PORT} ${MOCK_STATE} ${APP_TOKEN} ${USER_TOKEN}
    Wait Until Keyword Succeeds    30x    1s    Mock GLPI is healthy

    ${config} =    Run action    get-configuration
    Should Not Be True    ${config}[enabled]
    Should Be Equal    ${config}[destination][driver]    glpi
    Should Be Equal    ${config}[last_sync][status]    never
    ${builtin} =    Evaluate    [s for s in $config['available_sources'] if s['agent_id'] == 'ns8-cluster']
    Should Not Be Empty    ${builtin}
    Should Be True    ${builtin}[0][supported]

Check configuration validation rejects incomplete GLPI settings
    ${missing_tokens} =    Config JSON    true    ${EMPTY}    ${EMPTY}
    ${output} =    Action fails    configure-module    ${missing_tokens}
    Should Contain    ${output}    app_token_required

    ${invalid_url} =    Config JSON    true    ${APP_TOKEN}    ${USER_TOKEN}    not-a-url
    ${output} =    Action fails    configure-module    ${invalid_url}
    Should Contain    ${output}    invalid_url

Check cmdb-sync can be configured and keeps secrets private
    ${payload} =    Config JSON    true    ${APP_TOKEN}    ${USER_TOKEN}
    Configure    ${payload}

    ${output}  ${rc} =    Execute Command    api-cli run module/${module_id}/get-configuration --data '{}'
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}  0    ${output}
    Should Not Contain    ${output}    ${APP_TOKEN}
    Should Not Contain    ${output}    ${USER_TOKEN}
    ${config} =    Evaluate    json.loads($output)    modules=json
    Should Be True    ${config}[enabled]
    Should Be Equal    ${config}[destination][url]    ${GLPI_URL}
    Should Be True    ${config}[destination][glpi][app_token_set]
    Should Be True    ${config}[destination][glpi][user_token_set]

    ${output}  ${rc} =    Module state    stat -c %a config.json
    Should Be Equal As Integers    ${rc}  0
    Should Be Equal    ${output}    600

    ${output}  ${rc} =    Module state    systemctl --user is-active cmdb-sync.timer
    Should Be Equal As Integers    ${rc}  0
    Should Be Equal    ${output}    active
    ${output}  ${rc} =    Module state    systemctl --user is-enabled cmdb-sync.timer
    Should Be Equal As Integers    ${rc}  0
    Should Be Equal    ${output}    enabled

    ${output}  ${rc} =    Module state    grep -c ${APP_TOKEN} environment
    Should Not Be Equal As Integers    ${rc}  0    token leaked into state/environment
    ${output}  ${rc} =    Module state    python3 -c 'import agent,os; env=agent.redis_connect(use_replica=True).hgetall("module/"+os.environ["MODULE_ID"]+"/environment"); print(any("ci-app-token" in str(v) for v in env.values()))'
    Should Be Equal As Integers    ${rc}  0    ${output}
    Should Be Equal    ${output}    False

Check a live sync creates cluster assets in GLPI without duplicates
    ${result} =    Run action    run-sync
    Should Be Equal    ${result}[status]    success    ${result}
    Should Be Empty    ${result}[errors]
    Should Be True    ${result}[counts][assets_synced] >= 1    ${result}
    Should Be True    ${result}[counts][assets_created] >= 1    ${result}
    Should Be Equal    ${result}[sources][0][agent_id]    ns8-cluster

    ${state} =    Mock GLPI state
    Should Not Be Empty    ${state}[items][Computer]
    Should Not Be Empty    ${state}[items][Software]
    ${computer} =    Set Variable    ${state}[items][Computer][0]
    Should Contain    ${computer}[comment]    [NS8: ns8-cluster | node:

    ${before} =    Evaluate    sum(len(v) for v in $state['items'].values())

    ${result} =    Run action    run-sync
    Should Be Equal    ${result}[status]    success    ${result}
    Should Be Empty    ${result}[errors]
    Should Be Equal As Integers    ${result}[counts][assets_created]    0
    Should Be Equal As Integers    ${result}[counts][assets_updated]    0
    Should Be True    ${result}[counts][assets_unchanged] >= 1    ${result}

    ${state} =    Mock GLPI state
    ${after} =    Evaluate    sum(len(v) for v in $state['items'].values())
    Should Be Equal As Integers    ${after}    ${before}

    ${output}  ${rc} =    Execute Command    api-cli run module/${module_id}/get-configuration --data '{}'
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}  0
    Should Not Contain    ${output}    ${APP_TOKEN}
    ${config} =    Evaluate    json.loads($output)    modules=json
    Should Be Equal    ${config}[last_sync][status]    success
    Should Contain    ${config}[last_sync][summary]    Synced

Check disabling keeps saved tokens and stops the timer
    ${payload} =    Config JSON    false    ${EMPTY}    ${EMPTY}
    Configure    ${payload}
    ${config} =    Run action    get-configuration
    Should Not Be True    ${config}[enabled]
    Should Be True    ${config}[destination][glpi][app_token_set]
    Should Be True    ${config}[destination][glpi][user_token_set]
    ${output}  ${rc} =    Module state    systemctl --user is-active cmdb-sync.timer
    Should Not Be Equal As Integers    ${rc}  0
    ${output}  ${rc} =    Module state    systemctl --user is-enabled cmdb-sync.timer
    Should Not Be Equal As Integers    ${rc}  0

Check if cmdb-sync is removed correctly
    ${rc} =    Execute Command    remove-module --no-preserve ${module_id}
    ...    return_rc=True  return_stdout=False
    Should Be Equal As Integers    ${rc}  0
    Execute Command    systemctl stop cmdb-ci-glpi
