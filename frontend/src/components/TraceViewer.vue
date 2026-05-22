<template>
  <div class="trace-viewer">
    <div v-if="events.length === 0" class="trace-empty">
      Run a workflow to see trace events here.
    </div>
    <div v-for="(e, i) in events" :key="i" :class="['trace-event', e.type]">
      <div class="trace-icon">{{ iconFor(e.type) }}</div>
      <div class="trace-body">
        <div class="trace-title">{{ e.title }}</div>
        <div class="trace-detail">{{ e.detail }}</div>
        <div v-if="e.payload" class="trace-payload">
          <span v-if="e.payload.reason" class="trace-tag">{{ e.payload.reason }}</span>
          <span v-if="e.payload.tool_name" class="trace-tag badge-blue">{{ e.payload.tool_name }}</span>
          <span v-if="e.payload.cycle" class="trace-tag badge-amber">Cycle {{ e.payload.cycle }}</span>
          <span v-if="e.payload.task_index" class="trace-tag">Task {{ e.payload.task_index }}</span>
        </div>
      </div>
      <div class="trace-time">{{ formatTime(e.at) }}</div>
    </div>
  </div>
</template>

<script setup>
defineProps({ events: { type: Array, default: () => [] } })

function iconFor(type) {
  const icons = {
    run_started: '▶️', run_finished: '✅',
    node_entered: '🔵', node_exited: '⚫',
    route_selected: '🔀', message_generated: '💬',
    state_updated: '📌',
  }
  return icons[type] || '•'
}

function formatTime(at) {
  if (!at) return ''
  try { return new Date(at).toLocaleTimeString() } catch { return '' }
}
</script>

<style scoped>
.trace-viewer {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.trace-empty {
  padding: 24px;
  text-align: center;
  color: var(--text-muted);
  font-size: 0.8rem;
}

.trace-event {
  display: flex;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 6px;
  font-size: 0.78rem;
  animation: fadeInUp 0.25s ease-out;
}
.trace-event:hover { background: rgba(255,255,255,0.03); }

.trace-icon { flex-shrink: 0; font-size: 0.8rem; margin-top: 1px; }

.trace-body { flex: 1; min-width: 0; }
.trace-title { font-weight: 600; font-size: 0.78rem; }
.trace-detail { color: var(--text-secondary); font-size: 0.72rem; margin-top: 2px; }
.trace-payload { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }

.trace-tag {
  display: inline-block;
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 0.65rem;
  background: rgba(255,255,255,0.06);
  border: 1px solid var(--border-glass);
  color: var(--text-secondary);
}

.trace-time {
  font-size: 0.65rem;
  color: var(--text-muted);
  flex-shrink: 0;
  align-self: flex-start;
  margin-top: 2px;
}
</style>
