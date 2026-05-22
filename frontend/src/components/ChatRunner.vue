<template>
  <div class="chat-runner">
    <div class="chat-toolbar">
      <select class="glass-select" style="width:auto; flex:1;" :value="selectedWorkflowId" @change="$emit('selectWorkflow', $event.target.value)">
        <option value="" disabled>Select workflow...</option>
        <option v-for="w in workflows" :key="w.id" :value="w.id">{{ w.name }} ({{ w.type }})</option>
      </select>
      <button class="btn btn-sm" @click="$emit('newConversation')" :disabled="running">New</button>
    </div>

    <div class="chat-messages" ref="messagesEl">
      <div v-if="messages.length === 0" class="chat-empty">
        <div style="font-size:2rem;">🧬</div>
        <p>Select a workflow and start designing proteins.</p>
        <p style="font-size:0.75rem; color:var(--text-muted);">
          Try: "Design 5 monomer backbones, length 60-80 residues"
        </p>
      </div>

      <div v-for="(m, i) in messages" :key="i" :class="['chat-msg', m.role]">
        <div class="msg-avatar">
          {{ m.role === 'user' ? '👤' : m.role === 'error' ? '❌' : '🧬' }}
        </div>
        <div class="msg-content">
          <div class="msg-text">{{ m.content }}</div>
          <div v-if="m.artifacts?.route_agent_name" class="msg-agent">
            via {{ m.artifacts.route_agent_name }}
          </div>
        </div>
      </div>

      <div v-if="running" class="chat-msg assistant">
        <div class="msg-avatar">🧬</div>
        <div class="msg-content">
          <div class="typing-indicator"><span></span><span></span><span></span></div>
        </div>
      </div>
    </div>

    <div class="chat-input-bar">
      <textarea
        v-model="input"
        class="glass-input chat-input"
        placeholder="Describe your protein design task..."
        rows="2"
        :disabled="running"
        @keydown.enter.exact.prevent="send"
      ></textarea>
      <button class="btn btn-primary" @click="send" :disabled="running || !input.trim()">
        {{ running ? '...' : 'Send' }}
      </button>
    </div>
  </div>
</template>

<script setup>
import { ref, nextTick } from 'vue'

const props = defineProps({
  workflows: Array,
  selectedWorkflowId: String,
  messages: Array,
  running: Boolean,
})

defineEmits(['selectWorkflow', 'send', 'newConversation'])

const input = ref('')
const messagesEl = ref(null)

function send() {
  if (!input.value.trim() || props.running) return
  this.$emit('send', input.value)
  input.value = ''
  nextTick(() => {
    if (messagesEl.value) messagesEl.value.scrollTop = messagesEl.value.scrollHeight
  })
}
</script>

<style scoped>
.chat-runner {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.chat-toolbar {
  display: flex;
  gap: 8px;
  padding: 10px;
  border-bottom: 1px solid var(--border-glass);
  flex-shrink: 0;
}

.chat-messages {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.chat-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  height: 100%;
  color: var(--text-muted);
  text-align: center;
}

.chat-msg {
  display: flex;
  gap: 10px;
  max-width: 90%;
}
.chat-msg.user { align-self: flex-end; flex-direction: row-reverse; }
.chat-msg.assistant { align-self: flex-start; }
.chat-msg.error { align-self: flex-start; }

.msg-avatar {
  width: 32px; height: 32px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 1rem;
  flex-shrink: 0;
  background: rgba(255,255,255,0.05);
}

.msg-content {
  background: rgba(255,255,255,0.04);
  border: 1px solid var(--border-glass);
  border-radius: 12px;
  padding: 10px 14px;
  font-size: 0.875rem;
  line-height: 1.5;
}
.chat-msg.user .msg-content { background: rgba(99, 160, 255, 0.1); border-color: rgba(99, 160, 255, 0.2); }
.chat-msg.error .msg-content { background: rgba(248, 113, 113, 0.1); border-color: rgba(248, 113, 113, 0.2); }

.msg-agent { font-size: 0.7rem; color: var(--text-muted); margin-top: 4px; }
.msg-text { white-space: pre-wrap; word-break: break-word; }

.chat-input-bar {
  display: flex;
  gap: 8px;
  padding: 10px;
  border-top: 1px solid var(--border-glass);
  flex-shrink: 0;
}
.chat-input { resize: none; flex: 1; }

.typing-indicator {
  display: flex;
  gap: 4px;
  padding: 4px 0;
}
.typing-indicator span {
  width: 6px; height: 6px;
  border-radius: 50%;
  background: var(--text-muted);
  animation: typing 1.4s ease-in-out infinite;
}
.typing-indicator span:nth-child(2) { animation-delay: 0.2s; }
.typing-indicator span:nth-child(3) { animation-delay: 0.4s; }
@keyframes typing {
  0%, 60%, 100% { opacity: 0.3; transform: translateY(0); }
  30% { opacity: 1; transform: translateY(-4px); }
}
</style>
