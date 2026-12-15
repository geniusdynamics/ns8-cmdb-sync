<!--
  Copyright (C) 2026 Genius Dynamics
  SPDX-License-Identifier: GPL-3.0-or-later
-->
<template>
  <cv-grid fullWidth>
    <cv-row>
      <cv-column class="page-title">
        <h2>{{ $t("status.title") }}</h2>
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
    <cv-row v-if="error.runSync">
      <cv-column>
        <NsInlineNotification
          kind="error"
          :title="$t('action.run-sync')"
          :description="error.runSync"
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
      <cv-column :md="4" :max="4">
        <cv-tile light class="full-height">
          <h4 class="mg-bottom-sm">{{ $t("status.configuration") }}</h4>
          <p class="mg-bottom-sm">
            <strong>{{ $t("status.scheduled_sync") }}:</strong>
            {{ config.enabled ? $t("common.enabled") : $t("common.disabled") }}
          </p>
          <p class="mg-bottom-sm break-word">
            <strong>{{ $t("status.destination") }}:</strong>
            {{ config.destination.url || "-" }}
          </p>
          <p class="mg-bottom-sm">
            <strong>{{ $t("status.sources") }}:</strong>
            {{ activeSources }}
          </p>
          <NsButton
            kind="secondary"
            :icon="Restart20"
            :loading="loading.runSync"
            :disabled="
              loading.getConfiguration ||
              loading.runSync ||
              !config.destination.url
            "
            @click="triggerRunSync"
            >{{ $t("settings.sync_now") }}</NsButton
          >
        </cv-tile>
      </cv-column>
      <cv-column :md="8" :max="8">
        <cv-tile light class="full-height">
          <h4 class="mg-bottom-sm">{{ $t("status.last_sync") }}</h4>
          <cv-skeleton-text
            v-if="loading.getConfiguration"
            :paragraph="true"
            :line-count="3"
          />
          <template v-else>
            <p v-if="lastSync.status === 'never'" class="mg-bottom-sm">
              {{ $t("status.never") }}
            </p>
            <template v-else>
              <p class="mg-bottom-sm">
                <cv-tag
                  :kind="lastSyncKind"
                  :label="lastSyncLabel"
                ></cv-tag>
              </p>
              <p class="mg-bottom-sm">{{ lastSync.summary }}</p>
              <p class="mg-bottom-sm muted">{{ lastSync.finished_at }}</p>
              <cv-structured-list
                v-if="lastSync.sources && lastSync.sources.length"
                condensed
              >
                <template slot="headings">
                  <cv-structured-list-heading>{{
                    $t("status.source")
                  }}</cv-structured-list-heading>
                  <cv-structured-list-heading>{{
                    $t("status.assets_seen")
                  }}</cv-structured-list-heading>
                  <cv-structured-list-heading>{{
                    $t("status.assets_synced")
                  }}</cv-structured-list-heading>
                  <cv-structured-list-heading>{{
                    $t("status.assets_failed")
                  }}</cv-structured-list-heading>
                </template>
                <template slot="items">
                  <cv-structured-list-item
                    v-for="src in lastSync.sources"
                    :key="src.agent_id"
                  >
                    <cv-structured-list-data>{{
                      src.agent_id
                    }}</cv-structured-list-data>
                    <cv-structured-list-data>{{
                      src.assets_seen
                    }}</cv-structured-list-data>
                    <cv-structured-list-data>{{
                      src.assets_synced
                    }}</cv-structured-list-data>
                    <cv-structured-list-data>{{
                      src.assets_failed
                    }}</cv-structured-list-data>
                  </cv-structured-list-item>
                </template>
              </cv-structured-list>
              <div
                v-if="lastSync.errors && lastSync.errors.length"
                class="mg-top-md"
              >
                <h5 class="mg-bottom-sm">{{ $t("status.errors") }}</h5>
                <ul>
                  <li
                    v-for="(err, index) in lastSync.errors"
                    :key="index"
                    class="break-word"
                  >
                    {{ err.source }} {{ err.asset }}: {{ err.error }}
                  </li>
                </ul>
              </div>
              <div
                v-if="lastSync.warnings && lastSync.warnings.length"
                class="mg-top-md"
              >
                <h5 class="mg-bottom-sm">{{ $t("status.warnings") }}</h5>
                <ul>
                  <li
                    v-for="(warning, index) in lastSync.warnings"
                    :key="index"
                    class="break-word"
                  >
                    {{ warning }}
                  </li>
                </ul>
              </div>
            </template>
          </template>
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
  TaskService,
  IconService,
  UtilService,
  PageTitleService,
} from "@nethserver/ns8-ui-lib";

export default {
  name: "Status",
  mixins: [
    TaskService,
    QueryParamService,
    IconService,
    UtilService,
    PageTitleService,
  ],
  pageTitle() {
    return this.$t("status.title") + " - " + this.appName;
  },
  data() {
    return {
      q: { page: "status" },
      urlCheckInterval: null,
      config: {
        enabled: false,
        sync_cluster: false,
        sync_mode: "all",
        enabled_sources: [],
        destination: { url: "" },
        available_sources: [],
        last_sync: {
          status: "never",
          summary: "",
          finished_at: "",
          sources: [],
          errors: [],
          warnings: [],
        },
      },
      syncResult: null,
      loading: {
        getConfiguration: false,
        runSync: false,
      },
      error: {
        getConfiguration: "",
        runSync: "",
      },
    };
  },
  computed: {
    ...mapState(["instanceName", "core", "appName"]),
    lastSync() {
      return (
        this.config.last_sync || {
          status: "never",
          summary: "",
          finished_at: "",
          sources: [],
          errors: [],
          warnings: [],
        }
      );
    },
    lastSyncKind() {
      if (this.lastSync.status === "success") return "green";
      if (this.lastSync.status === "partial") return "warm-gray";
      if (this.lastSync.status === "failed") return "red";
      return "gray";
    },
    lastSyncLabel() {
      return this.$t("status." + (this.lastSync.status || "never"));
    },
    activeSources() {
      const external = (this.config.available_sources || []).filter(
        (src) => src.kind !== "builtin" && src.supported
      );
      let count = 0;
      if (this.config.sync_cluster) count++;
      if (this.config.sync_mode === "selected") {
        count += external.filter((src) =>
          (this.config.enabled_sources || []).includes(src.agent_id)
        ).length;
      } else {
        count += external.length;
      }
      return count;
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
      this.config = {
        enabled: Boolean(cfg.enabled),
        sync_cluster: cfg.sync_cluster !== false,
        sync_mode: cfg.sync_mode || "all",
        enabled_sources: cfg.enabled_sources || [],
        destination: cfg.destination || { url: "" },
        available_sources: cfg.available_sources || [],
        last_sync: cfg.last_sync || {
          status: "never",
          summary: "",
          finished_at: "",
          sources: [],
          errors: [],
          warnings: [],
        },
      };
      this.loading.getConfiguration = false;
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
      this.getConfiguration();
    },
    runSyncCompleted(taskContext, taskResult) {
      this.loading.runSync = false;
      const result = (taskResult && taskResult.output) || {};
      this.syncResult = result;
      if (result.status && result.status !== "never") {
        this.config.last_sync = result;
      }
      this.getConfiguration();
    },
  },
};
</script>

<style scoped lang="scss">
@import "../styles/carbon-utils";
.mg-bottom-sm {
  margin-bottom: $spacing-03;
}
.mg-top-md {
  margin-top: $spacing-05;
}
.full-height {
  height: 100%;
}
.break-word {
  word-wrap: break-word;
  max-width: 30vw;
}
.muted {
  color: $text-02;
}
</style>
