<!--
  Copyright (C) 2026 Genius Dynamics
  SPDX-License-Identifier: GPL-3.0-or-later
-->
<template>
  <cv-grid fullWidth>
    <cv-row>
      <cv-column class="page-title">
        <h2>{{ $t("settings.title") }}</h2>
      </cv-column>
    </cv-row>
    <cv-row v-if="error.getConfiguration">
      <cv-column>
        <NsInlineNotification
          kind="error"
          :title="$t('action.get-configuration')"
          :description="error.getConfiguration"
          :showCloseButton="false"
        />
      </cv-column>
    </cv-row>
    <cv-row v-if="syncResult">
      <cv-column>
        <NsInlineNotification
          :kind="syncNotificationKind"
          :title="$t('settings.sync_result')"
          :description="syncResult.summary"
          :showCloseButton="false"
        />
      </cv-column>
    </cv-row>
    <cv-row>
      <cv-column>
        <cv-tile light>
          <cv-form @submit.prevent="configureModule">
            <h4 class="mg-bottom">{{ $t("settings.schedule") }}</h4>
            <NsToggle
              value="syncEnabled"
              :label="$t('settings.enable_scheduled_sync')"
              v-model="enabled"
              :disabled="busy"
              class="mg-bottom"
            >
              <template #tooltip>
                {{ $t("settings.enable_scheduled_sync_tooltip") }}
              </template>
              <template slot="text-left">{{ $t("common.disabled") }}</template>
              <template slot="text-right">{{ $t("common.enabled") }}</template>
            </NsToggle>
            <p class="hint mg-bottom">
              {{ $t("settings.last_sync") }}:
              <template v-if="lastSync.status === 'never'">
                {{ $t("status.never") }}
              </template>
              <template v-else>
                {{ lastSync.summary }} ({{ lastSync.finished_at }})
              </template>
            </p>

            <h4 class="mg-bottom">{{ $t("settings.destination") }}</h4>
            <cv-select
              v-model="destination.driver"
              :label="$t('settings.destination_driver')"
              :disabled="busy"
              class="mg-bottom maxwidth"
            >
              <cv-select-option value="glpi">GLPI (REST API)</cv-select-option>
            </cv-select>

            <div v-if="glpiInstances.length" class="mg-bottom maxwidth">
              <p class="mg-bottom-sm">{{ $t("settings.glpi_instances_found") }}</p>
              <div
                v-for="inst in glpiInstances"
                :key="inst.module_id"
                class="instance-row"
              >
                <span>
                  <strong>{{ inst.module_id }}</strong
                  >: {{ inst.url }}
                </span>
                <NsButton
                  kind="ghost"
                  size="small"
                  type="button"
                  :disabled="busy"
                  @click="useGlpiInstance(inst)"
                  >{{ $t("settings.use_instance") }}</NsButton
                >
              </div>
            </div>

            <NsTextInput
              :label="$t('settings.destination_url')"
              placeholder="https://glpi.example.org"
              v-model.trim="destination.url"
              :helper-text="$t('settings.destination_url_hint')"
              :invalid-message="error.url"
              :disabled="busy"
              ref="url"
              class="mg-bottom maxwidth"
            />

            <template v-if="destination.driver === 'glpi'">
              <NsTextInput
                type="password"
                autocomplete="new-password"
                :label="$t('settings.glpi_app_token')"
                v-model="appToken"
                :placeholder="
                  destination.glpi.app_token_set ? $t('common.unchanged') : ''
                "
                :helper-text="
                  destination.glpi.app_token_set
                    ? $t('settings.token_saved_hint')
                    : $t('settings.glpi_token_hint')
                "
                :invalid-message="error.app_token"
                :disabled="busy"
                ref="app_token"
                class="mg-bottom maxwidth"
              />
              <NsTextInput
                type="password"
                autocomplete="new-password"
                :label="$t('settings.glpi_user_token')"
                v-model="userToken"
                :placeholder="
                  destination.glpi.user_token_set ? $t('common.unchanged') : ''
                "
                :helper-text="
                  destination.glpi.user_token_set
                    ? $t('settings.token_saved_hint')
                    : $t('settings.glpi_token_hint')
                "
                :invalid-message="error.user_token"
                :disabled="busy"
                ref="user_token"
                class="mg-bottom maxwidth"
              />
              <NsToggle
                value="createTickets"
                :label="$t('settings.create_tickets')"
                v-model="destination.create_tickets"
                :disabled="busy"
                class="mg-bottom"
              >
                <template #tooltip>
                  {{ $t("settings.create_tickets_tooltip") }}
                </template>
                <template slot="text-left">{{ $t("common.disabled") }}</template>
                <template slot="text-right">{{ $t("common.enabled") }}</template>
              </NsToggle>
              <NsTextInput
                v-if="destination.create_tickets"
                type="number"
                :label="$t('settings.renewal_days')"
                v-model.number="destination.renewal_days"
                :invalid-message="error.renewal_days"
                :disabled="busy"
                ref="renewal_days"
                class="mg-bottom narrow"
              />
              <NsToggle
                value="verifySsl"
                :label="$t('settings.verify_ssl')"
                v-model="destination.verify_ssl"
                :disabled="busy"
                class="mg-bottom"
              >
                <template #tooltip>
                  {{ $t("settings.verify_ssl_tooltip") }}
                </template>
                <template slot="text-left">{{ $t("common.disabled") }}</template>
                <template slot="text-right">{{ $t("common.enabled") }}</template>
              </NsToggle>
            </template>

            <h4 class="mg-bottom">{{ $t("settings.sources") }}</h4>
            <NsToggle
              value="syncCluster"
              :label="$t('settings.sync_cluster_source')"
              v-model="sync_cluster"
              :disabled="busy"
              class="mg-bottom"
            >
              <template #tooltip>
                {{ $t("settings.sync_cluster_source_tooltip") }}
              </template>
              <template slot="text-left">{{ $t("common.disabled") }}</template>
              <template slot="text-right">{{ $t("common.enabled") }}</template>
            </NsToggle>

            <cv-select
              v-model="sync_mode"
              :label="$t('settings.external_sources_mode')"
              :helper-text="$t('settings.external_sources_mode_hint')"
              :disabled="busy"
              class="mg-bottom maxwidth"
            >
              <cv-select-option value="all">
                {{ $t("settings.sync_all_sources") }}
              </cv-select-option>
              <cv-select-option value="selected">
                {{ $t("settings.sync_selected_sources") }}
              </cv-select-option>
            </cv-select>

            <NsInlineNotification
              v-if="!externalSources.length"
              kind="info"
              :title="$t('settings.no_external_sources')"
              :description="$t('settings.no_external_sources_description')"
              :showCloseButton="false"
              class="mg-bottom"
            />
            <div v-else class="mg-bottom selected-sources">
              <NsCheckbox
                v-for="src in externalSources"
                :key="src.agent_id"
                v-model="enabled_sources"
                :value="src.agent_id"
                :label="sourceLabel(src)"
                :disabled="busy || sync_mode !== 'selected'"
              />
            </div>

            <NsInlineNotification
              v-if="error.configureModule"
              kind="error"
              :title="$t('action.configure-module')"
              :description="error.configureModule"
              :showCloseButton="false"
              class="mg-bottom"
            />
            <NsInlineNotification
              v-if="error.runSync"
              kind="error"
              :title="$t('action.run-sync')"
              :description="error.runSync"
              :showCloseButton="false"
              class="mg-bottom"
            />
            <div>
              <NsButton
                kind="primary"
                :icon="Save20"
                :loading="loading.configureModule"
                :disabled="busy"
                >{{ $t("common.save") }}</NsButton
              >
              <NsButton
                kind="secondary"
                type="button"
                class="mg-left-sm"
                :icon="Restart20"
                :loading="loading.runSync"
                :disabled="busy || !destination.url"
                @click="triggerRunSync"
                >{{ $t("settings.sync_now") }}</NsButton
              >
            </div>
          </cv-form>
        </cv-tile>
      </cv-column>
    </cv-row>
  </cv-grid>
</template>

<script>
import to from "await-to-js";
import { mapState } from "vuex";
import {
  QueryParamService,
  UtilService,
  TaskService,
  IconService,
  PageTitleService,
} from "@nethserver/ns8-ui-lib";

export default {
  name: "Settings",
  mixins: [
    TaskService,
    IconService,
    UtilService,
    QueryParamService,
    PageTitleService,
  ],
  pageTitle() {
    return this.$t("settings.title") + " - " + this.appName;
  },
  data() {
    return {
      q: { page: "settings" },
      urlCheckInterval: null,
      enabled: false,
      sync_cluster: true,
      sync_mode: "all",
      enabled_sources: [],
      available_sources: [],
      glpi_instances: [],
      lastSync: { status: "never", summary: "", finished_at: "" },
      syncResult: null,
      destination: {
        driver: "glpi",
        url: "",
        verify_ssl: true,
        create_tickets: true,
        renewal_days: 30,
        glpi: {
          app_token_set: false,
          user_token_set: false,
        },
      },
      appToken: "",
      userToken: "",
      loading: {
        getConfiguration: false,
        configureModule: false,
        runSync: false,
      },
      error: {
        getConfiguration: "",
        configureModule: "",
        runSync: "",
        url: "",
        app_token: "",
        user_token: "",
        token: "",
        renewal_days: "",
        driver: "",
      },
    };
  },
  computed: {
    ...mapState(["instanceName", "core", "appName"]),
    busy() {
      return (
        this.loading.getConfiguration ||
        this.loading.configureModule ||
        this.loading.runSync
      );
    },
    sourceList() {
      const list = [...this.available_sources];
      for (const agent_id of this.enabled_sources) {
        if (!list.some((src) => src.agent_id === agent_id)) {
          list.push({
            agent_id,
            module_id: agent_id.replace(/^module\//, ""),
            provider: "",
            schema_version: "",
            node: "",
            ui_name: "",
            kind: "module",
            supported: false,
            missing: true,
          });
        }
      }
      return list;
    },
    externalSources() {
      return this.sourceList.filter((src) => src.kind !== "builtin");
    },
    syncNotificationKind() {
      if (!this.syncResult) return "info";
      if (this.syncResult.status === "success") return "success";
      if (this.syncResult.status === "partial") return "warning";
      return "error";
    },
  },
  created() {
    this.getConfiguration();
  },
  beforeRouteEnter(to, from, next) {
    next((vm) => {
      vm.watchQueryData(vm);
      vm.urlCheckInterval = vm.initUrlBindingForApp(vm, vm.q.page);
    });
  },
  beforeRouteLeave(to, from, next) {
    clearInterval(this.urlCheckInterval);
    next();
  },
  methods: {
    async getConfiguration() {
      this.loading.getConfiguration = true;
      this.error.getConfiguration = "";
      const taskAction = "get-configuration";
      const eventId = this.getUuid();
      this.core.$root.$once(
        `${taskAction}-aborted-${eventId}`,
        this.getConfigurationAborted
      );
      this.core.$root.$once(
        `${taskAction}-completed-${eventId}`,
        this.getConfigurationCompleted
      );
      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: taskAction,
          extra: {
            title: this.$t("action." + taskAction),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.error.getConfiguration = this.getErrorMessage(err);
        this.loading.getConfiguration = false;
      }
    },
    getConfigurationAborted(taskResult, taskContext) {
      console.error(`${taskContext.action} aborted`, taskResult);
      this.error.getConfiguration = this.$t("error.generic_error");
      this.loading.getConfiguration = false;
    },
    getConfigurationCompleted(taskContext, taskResult) {
      const cfg = taskResult.output || {};
      this.enabled = Boolean(cfg.enabled);
      this.sync_cluster = cfg.sync_cluster !== false;
      this.sync_mode = cfg.sync_mode || "all";
      this.enabled_sources = cfg.enabled_sources || [];
      this.available_sources = cfg.available_sources || [];
      this.glpi_instances = cfg.glpi_instances || [];
      this.lastSync = cfg.last_sync || {
        status: "never",
        summary: "",
        finished_at: "",
      };
      if (cfg.destination) {
        this.destination.driver = cfg.destination.driver || "glpi";
        this.destination.url = cfg.destination.url || "";
        this.destination.verify_ssl = cfg.destination.verify_ssl !== false;
        this.destination.create_tickets =
          cfg.destination.create_tickets !== false;
        this.destination.renewal_days = cfg.destination.renewal_days || 30;
        this.destination.glpi = {
          app_token_set: Boolean(
            cfg.destination.glpi && cfg.destination.glpi.app_token_set
          ),
          user_token_set: Boolean(
            cfg.destination.glpi && cfg.destination.glpi.user_token_set
          ),
        };
      }
      // Offer the only installed GLPI instance when no URL has been saved yet.
      if (!this.destination.url && this.glpi_instances.length === 1) {
        this.destination.url = this.glpi_instances[0].url;
      }
      this.appToken = "";
      this.userToken = "";
      this.loading.getConfiguration = false;
    },
    useGlpiInstance(inst) {
      this.destination.url = inst.url;
    },
    sourceLabel(src) {
      if (src.kind === "builtin") {
        return this.$t("settings.ns8_cluster_source");
      }
      if (src.missing) {
        return `${src.module_id} (${this.$t("settings.source_unavailable")})`;
      }
      const parts = [src.module_id];
      if (src.provider) parts.push(src.provider);
      if (src.node) parts.push(`${this.$t("settings.node")} ${src.node}`);
      if (!src.supported) {
        parts.push(this.$t("settings.unsupported_source"));
      }
      return parts.join(" · ");
    },
    validateConfigureModule() {
      this.clearErrors(this);
      let ok = true;
      const url = (this.destination.url || "").trim();
      if (this.enabled && !url) {
        this.error.url = this.$t("settings.url_required");
        if (ok) this.focusElement("url");
        ok = false;
      } else if (url && !/^https?:\/\/[^\s]+/.test(url)) {
        this.error.url = this.$t("settings.invalid_url");
        if (ok) this.focusElement("url");
        ok = false;
      }
      if (this.enabled && this.destination.driver === "glpi") {
        if (!this.destination.glpi.app_token_set && !this.appToken.trim()) {
          this.error.app_token = this.$t("settings.app_token_required");
          if (ok) this.focusElement("app_token");
          ok = false;
        }
        if (!this.destination.glpi.user_token_set && !this.userToken.trim()) {
          this.error.user_token = this.$t("settings.user_token_required");
          if (ok) this.focusElement("user_token");
          ok = false;
        }
      }
      if (this.destination.driver === "glpi" && this.destination.create_tickets) {
        const days = Number(this.destination.renewal_days);
        if (!Number.isInteger(days) || days < 1 || days > 365) {
          this.error.renewal_days = this.$t("settings.invalid_renewal_days");
          if (ok) this.focusElement("renewal_days");
          ok = false;
        }
      }
      return ok;
    },
    configureModuleData() {
      return {
        enabled: this.enabled,
        sync_cluster: this.sync_cluster,
        sync_mode: this.sync_mode,
        enabled_sources: this.enabled_sources,
        destination: {
          driver: this.destination.driver,
          url: (this.destination.url || "").trim(),
          verify_ssl: this.destination.verify_ssl,
          create_tickets: this.destination.create_tickets,
          renewal_days: Number(this.destination.renewal_days) || 30,
          glpi: {
            app_token: this.appToken,
            user_token: this.userToken,
          },
        },
      };
    },
    configureModuleValidationFailed(validationErrors) {
      this.loading.configureModule = false;
      let focused = false;
      for (const verr of validationErrors || []) {
        const param = verr.parameter || "configureModule";
        if (param in this.error) {
          this.error[param] = this.$t("settings." + verr.error);
          if (
            !focused &&
            ["url", "app_token", "user_token", "renewal_days"].includes(param)
          ) {
            this.focusElement(param);
            focused = true;
          }
        } else {
          this.error.configureModule = this.$t("settings." + verr.error);
        }
      }
    },
    async configureModule() {
      if (!this.validateConfigureModule()) {
        return;
      }
      this.loading.configureModule = true;
      this.error.configureModule = "";
      this.syncResult = null;
      const taskAction = "configure-module";
      const eventId = this.getUuid();
      this.core.$root.$once(
        `${taskAction}-aborted-${eventId}`,
        this.configureModuleAborted
      );
      this.core.$root.$once(
        `${taskAction}-validation-failed-${eventId}`,
        this.configureModuleValidationFailed
      );
      this.core.$root.$once(
        `${taskAction}-completed-${eventId}`,
        this.configureModuleCompleted
      );
      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: taskAction,
          data: this.configureModuleData(),
          extra: {
            title: this.$t("settings.instance_configuration", {
              instance: this.instanceName,
            }),
            description: this.$t("settings.configuring"),
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        console.error(`error creating task ${taskAction}`, err);
        this.error.configureModule = this.getErrorMessage(err);
        this.loading.configureModule = false;
      }
    },
    configureModuleAborted(taskResult, taskContext) {
      console.error(`${taskContext.action} aborted`, taskResult);
      this.error.configureModule = this.$t("error.generic_error");
      this.loading.configureModule = false;
    },
    configureModuleCompleted() {
      this.loading.configureModule = false;
      this.appToken = "";
      this.userToken = "";
      this.getConfiguration();
    },
    async triggerRunSync() {
      this.loading.runSync = true;
      this.error.runSync = "";
      this.syncResult = null;
      const taskAction = "run-sync";
      const eventId = this.getUuid();
      this.core.$root.$once(
        `${taskAction}-aborted-${eventId}`,
        this.runSyncAborted
      );
      this.core.$root.$once(
        `${taskAction}-completed-${eventId}`,
        this.runSyncCompleted
      );
      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: taskAction,
          data: {},
          extra: {
            title: this.$t("action." + taskAction),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.error.runSync = this.getErrorMessage(err);
        this.loading.runSync = false;
      }
    },
    runSyncAborted(taskResult, taskContext) {
      console.error(`${taskContext.action} aborted`, taskResult);
      let message = this.$t("error.generic_error");
      if (typeof taskResult === "string" && taskResult.trim()) {
        message = taskResult.trim();
      } else if (taskResult && taskResult.error) {
        message = String(taskResult.error);
      } else if (taskResult && taskResult.output) {
        message = String(taskResult.output);
      }
      this.error.runSync = message;
      this.loading.runSync = false;
    },
    runSyncCompleted(taskContext, taskResult) {
      this.loading.runSync = false;
      const result = (taskResult && taskResult.output) || {};
      this.syncResult = result;
      if (result.status && result.status !== "never") {
        this.lastSync = result;
      }
      if (result.errors && result.errors.length) {
        this.error.runSync = result.errors
          .slice(0, 5)
          .map((e) =>
            `${e.source || ""} ${e.asset || ""}: ${e.error}`.trim()
          )
          .join("\n");
      }
    },
  },
};
</script>

<style scoped lang="scss">
@import "../styles/carbon-utils";
.mg-bottom {
  margin-bottom: $spacing-06;
}
.mg-bottom-sm {
  margin-bottom: $spacing-03;
}
.maxwidth {
  max-width: 38rem;
}
.narrow {
  max-width: 16rem;
}
.hint {
  color: $text-02;
}
.selected-sources {
  max-width: 38rem;
}
.instance-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $spacing-03;
  padding: $spacing-03 0;
  border-bottom: 1px solid $ui-03;
}
.mg-left-sm {
  margin-left: $spacing-05;
}
</style>
