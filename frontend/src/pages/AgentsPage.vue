<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="page-title">🤖 Agents</h1>
        <p class="page-sub">Configure LLM-powered specialist agents with skills and capabilities.</p>
      </div>
      <button class="btn btn-primary" @click="showForm = !showForm">
        {{ showForm ? 'Cancel' : '+ New Agent' }}
      </button>
    </div>

    <!-- Create/Edit Form -->
    <div v-if="showForm" class="glass-panel anim-fade-up" style="padding:20px; margin-top:16px;">
      <div class="form-grid">
        <div>
          <label class="glass-label">Name</label>
          <input v-model="form.name" class="glass-input" placeholder="e.g. DesignAdvisor" />
        </div>
      </div>
      <div style="margin-top:10px;">
        <label class="glass-label">Description</label>
        <input v-model="form.description" class="glass-input" placeholder="What this agent does" />
      </div>
      <div style="margin-top:10px;">
        <label class="glass-label">System Prompt</label>
        <textarea v-model="form.system_prompt" class="glass-textarea" rows="5"
          placeholder="You are a protein design specialist..."></textarea>
      </div>
      <div style="margin-top:10px;">
        <label class="glass-label">Skills</label>
        <div class="skill-chips">
          <label v-for="s in skills" :key="s.id" class="skill-chip" :class="{ active: form.skill_ids.includes(s.id) }">
            <input type="checkbox" :value="s.id" v-model="form.skill_ids" style="display:none;" />
            {{ s.name }}
          </label>
        </div>
      </div>
      <div style="margin-top:10px;">
        <label class="glass-label">Built-in Capabilities</label>
        <div class="skill-chips">
          <label class="skill-chip" :class="{ active: form.builtin_capabilities.includes('filesystem') }">
            <input type="checkbox" value="filesystem" v-model="form.builtin_capabilities" style="display:none;" />
            Filesystem (read/write/list)
          </label>
        </div>
      </div>
      <button class="btn btn-primary" @click="saveAgent" style="margin-top:16px;">
        {{ editingId ? 'Update Agent' : 'Create Agent' }}
      </button>
    </div>

    <!-- Agent List -->
    <div v-for="a in agents" :key="a.id" class="glass-panel agent-card anim-fade-up" style="padding:16px; margin-top:12px;">
      <div class="agent-head">
        <div>
          <strong>{{ a.name }}</strong>
          <span class="badge badge-blue" style="margin-left:8px;">{{ a.skill_ids.length }} skills</span>
        </div>
        <div class="agent-actions">
          <button class="btn btn-sm" @click="editAgent(a)">Edit</button>
          <button class="btn btn-sm btn-danger" @click="deleteAgent(a.id)">Delete</button>
        </div>
      </div>
      <p style="color:var(--text-secondary); font-size:0.825rem; margin-top:4px;">{{ a.description }}</p>
      <details style="margin-top:8px;">
        <summary style="cursor:pointer; font-size:0.8rem; color:var(--text-muted);">System Prompt</summary>
        <pre class="prompt-preview">{{ a.system_prompt }}</pre>
      </details>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { api } from '../api.js'

const agents = ref([])
const skills = ref([])
const showForm = ref(false)
const editingId = ref(null)
const form = ref({ name: '', description: '', system_prompt: '', skill_ids: [], builtin_capabilities: [] })

onMounted(async () => {
  try {
    agents.value = await api.listAgents()
    skills.value = await api.listSkills()
  } catch { /* offline */ }
})

function resetForm() {
  form.value = { name: '', description: '', system_prompt: '', skill_ids: [], builtin_capabilities: [] }
  editingId.value = null
}

function editAgent(a) {
  form.value = {
    name: a.name,
    description: a.description,
    system_prompt: a.system_prompt,
    skill_ids: [...a.skill_ids],
    builtin_capabilities: [...a.builtin_capabilities],
  }
  editingId.value = a.id
  showForm.value = true
}

async function saveAgent() {
  try {
    if (editingId.value) {
      const updated = await api.updateAgent(editingId.value, form.value)
      const idx = agents.value.findIndex(a => a.id === editingId.value)
      if (idx >= 0) agents.value[idx] = updated
    } else {
      const created = await api.createAgent(form.value)
      agents.value.push(created)
    }
    resetForm()
    showForm.value = false
  } catch (e) { alert('Save failed: ' + e.message) }
}

async function deleteAgent(id) {
  if (!confirm('Delete this agent?')) return
  try {
    await api.deleteAgent(id)
    agents.value = agents.value.filter(a => a.id !== id)
  } catch (e) { alert('Delete failed: ' + e.message) }
}
</script>

<style scoped>
.page { max-width: 800px; margin: 0 auto; padding: 24px 0; }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; }
.page-title { font-size: 1.5rem; font-weight: 700; }
.page-sub { color: var(--text-secondary); margin-top: 4px; font-size: 0.875rem; }
.form-grid { display: grid; gap: 12px; }
.agent-card { transition: all 0.2s; }
.agent-head { display: flex; justify-content: space-between; align-items: center; }
.agent-actions { display: flex; gap: 6px; }
.prompt-preview {
  background: rgba(0,0,0,0.3);
  padding: 12px;
  border-radius: var(--radius-sm);
  font-size: 0.75rem;
  color: var(--text-secondary);
  white-space: pre-wrap;
  max-height: 200px;
  overflow-y: auto;
  margin-top: 6px;
}
.skill-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.skill-chip {
  padding: 4px 12px;
  border-radius: 99px;
  border: 1px solid var(--border-glass);
  font-size: 0.75rem;
  cursor: pointer;
  transition: all 0.2s;
  color: var(--text-secondary);
}
.skill-chip:hover { border-color: var(--border-active); }
.skill-chip.active { background: rgba(99, 160, 255, 0.15); border-color: var(--accent); color: var(--accent); }
</style>
