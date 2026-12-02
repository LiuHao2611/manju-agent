<script setup>
import { useT2i } from '../composables/useT2i.js'
const { services, difyReady, ollamaReady, difyBusy, startDify, stopDify, loadingServices, refreshServices } = useT2i()
</script>

<template>
  <div class="svc-bar">
    <div class="svc" :class="services.docker?.reachable ? 'ok' : 'bad'">
      <span class="dot" /> Docker
      <small>{{ services.docker?.reachable ? '已运行' : '未运行（请启动 Docker Desktop）' }}</small>
    </div>
    <div class="svc" :class="difyReady ? 'ok' : (services.dify?.reachable ? 'warn' : 'bad')">
      <span class="dot" /> Dify
      <small>
        <template v-if="difyReady">编排已就绪</template>
        <template v-else-if="!services.dify?.reachable">未启动</template>
        <template v-else-if="!services.dify?.configured">未配置 API Key</template>
        <template v-else-if="!services.dify?.key_valid">API Key 无效</template>
        <template v-else>未就绪</template>
      </small>
      <button v-if="!services.dify?.reachable && services.docker?.reachable" class="mini-btn"
        :disabled="difyBusy" @click="startDify">{{ difyBusy ? '启动中…' : '启动 Dify' }}</button>
      <button v-else-if="services.dify?.reachable" class="mini-btn ghost"
        :disabled="difyBusy" @click="stopDify">{{ difyBusy ? '停止中…' : '停止' }}</button>
      <button v-else class="mini-btn" disabled title="需先启动 Docker Desktop">启动 Dify</button>
    </div>
    <div class="svc" :class="ollamaReady ? 'ok' : (services.ollama?.reachable ? 'warn' : 'bad')">
      <span class="dot" /> Ollama
      <small>
        <template v-if="ollamaReady">已就绪</template>
        <template v-else-if="services.ollama?.reachable">模型未加载</template>
        <template v-else>未启动</template>
      </small>
    </div>
    <div class="svc" :class="services.comfyui?.reachable ? 'ok' : 'bad'">
      <span class="dot" /> ComfyUI
      <small>{{ services.comfyui?.reachable ? '已连接' : '未启动' }}</small>
    </div>
    <div class="svc ok">
      <span class="dot" /> 模型 Realistic_Vision
      <small>本地 SD1.5</small>
    </div>
    <button class="btn sm ghost svc-refresh" :disabled="loadingServices" @click="refreshServices">
      {{ loadingServices ? '刷新中…' : '刷新状态' }}
    </button>
  </div>
</template>
