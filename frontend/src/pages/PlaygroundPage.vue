<template>
  <div class="playground">
    <!-- Left: Graph -->
    <div class="pg-panel pg-left" :class="{ collapsed: leftCollapsed }">
      <div class="panel-header">
        <span>🔀 Pipeline DAG</span>
        <button class="btn btn-sm" @click="leftCollapsed = !leftCollapsed">
          {{ leftCollapsed ? '▶' : '◀' }}
        </button>
      </div>
      <GraphViewer v-if="!leftCollapsed" :graph="graph" :active-node="activeNode" />
    </div>

    <!-- Center: Chat -->
    <div class="pg-panel pg-center">
      <ChatRunner
        :workflows="workflows"
        :selected-workflow-id="selectedWorkflowId"
        :messages="messages"
        :running="running"
        @select-workflow="selectWorkflow"
        @send="sendMessage"
        @new-conversation="newConversation"
      />
    </div>

    <!-- Right: Trace -->
    <div class="pg-panel pg-right" :class="{ collapsed: rightCollapsed }">
      <div class="panel-header">
        <span>📋 Trace</span>
        <button class="btn btn-sm" @click="rightCollapsed = !rightCollapsed">
          {{ rightCollapsed ? '◀' : '▶' }}
        </button>
      </div>
      <TraceViewer v-if="!rightCollapsed" :events="traceEvents" />
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { api, streamRun } from '../api.js'
import ChatRunner from '../components/ChatRunner.vue'
import GraphViewer from '../components/GraphViewer.vue'
import TraceViewer from '../components/TraceViewer.vue'

const workflows = ref([])
const selectedWorkflowId = ref(null)
const messages = ref([])
const traceEvents = ref([])
const graph = ref({ nodes: [], edges: [] })
const running = ref(false)
const activeNode = ref(null)
const leftCollapsed = ref(false)
const rightCollapsed = ref(false)
let conversationId = null

onMounted(async () => {
  try {
    workflows.value = await api.listWorkflows()
    if (workflows.value.length) {
      selectedWorkflowId.value = workflows.value[0].id
      await loadGraph()
    }
  } catch { /* offline */ }
})

async function loadGraph() {
  if (!selectedWorkflowId.value) return
  try {
    graph.value = await api.getWorkflowGraph(selectedWorkflowId.value)
  } catch { graph.value = { nodes: [], edges: [] } }
}

function selectWorkflow(id) {
  selectedWorkflowId.value = id
  loadGraph()
}

function newConversation() {
  messages.value = []
  traceEvents.value = []
  conversationId = null
  activeNode.value = null
}

function sendMessage(text) {
  if (!text.trim() || !selectedWorkflowId.value || running.value) return

  messages.value.push({ role: 'user', content: text })
  traceEvents.value = []
  running.value = true

  streamRun(selectedWorkflowId.value, text, conversationId, {
    onTrace(event) {
      traceEvents.value.push(event)
      if (event.type === 'node_entered') {
        activeNode.value = event.payload?.node_id || null
      } else if (event.type === 'node_exited') {
        activeNode.value = null
      }
    },
    onFinal(result) {
      conversationId = result.conversation_id
      messages.value.push({ role: 'assistant', content: result.assistant_message, artifacts: result.artifacts })
      activeNode.value = null
      running.value = false
    },
    onError(err) {
      messages.value.push({ role: 'error', content: 'Error: ' + (err.message || 'Unknown error') })
      running.value = false
    },
    onEnd() {},
  })
}
</script>

<style scoped>
.playground {
  display: flex;
  gap: 12px;
  flex: 1;
  min-height: 0;
  height: calc(100vh - 90px);
}

.pg-panel {
  display: flex;
  flex-direction: column;
  background: var(--bg-panel);
  border: 1px solid var(--border-glass);
  border-radius: var(--radius);
  overflow: hidden;
}

.pg-left { width: 280px; flex-shrink: 0; }
.pg-left.collapsed { width: 48px; }
.pg-center { flex: 1; min-width: 0; }
.pg-right { width: 320px; flex-shrink: 0; }
.pg-right.collapsed { width: 48px; }

.panel-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 14px;
  border-bottom: 1px solid var(--border-glass);
  font-size: 0.85rem;
  font-weight: 600;
  flex-shrink: 0;
}
</style>
