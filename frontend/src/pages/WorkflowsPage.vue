<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="page-title">🔀 Workflows</h1>
        <p class="page-sub">Configure multi-agent orchestration workflows.</p>
      </div>
      <button class="btn btn-primary" @click="showForm = !showForm">
        {{ showForm ? 'Cancel' : '+ New Workflow' }}
      </button>
    </div>

    <!-- Templates -->
    <div class="glass-panel" style="padding:16px; margin-top:16px;" v-if="!showForm">
      <h3 style="font-size:0.875rem; margin-bottom:10px; color:var(--text-secondary);">Workflow Templates</h3>
      <div class="template-grid">
        <div v-for="t in templates" :key="t.type" class="template-card" @click="createFromTemplate(t)">
          <strong>{{ t.label }}</strong>
          <p>{{ t.description }}</p>
          <span class="badge badge-blue">Needs {{ t.required_agent_count }}+ agents</span>
        </div>
      </div>
    </div>

    <!-- Create Form -->
    <div v-if="showForm" class="glass-panel anim-fade-up" style="padding:20px; margin-top:16px;">
      <div>
        <label class="glass-label">Name</label>
        <input v-model="form.name" class="glass-input" placeholder="e.g. Protein Design Pipeline" />
      </div>
      <div style="margin-top:10px;">
        <label class="glass-label">Workflow Type</label>
        <select v-model="form.type" class="glass-select">
          <option value="single_agent_chat">Single Agent Chat</option>
          <option value="router_specialists">Router + Specialists</option>
          <option value="planner_executor">Planner + Executor</option>
          <option value="supervisor_dynamic">Supervisor Dynamic Loop</option>
        </select>
      </div>
      <div style="margin-top:10px;">
        <label class="glass-label">Specialist Agents</label>
        <div class="skill-chips">
          <label v-for="a in agents" :key="a.id" class="skill-chip"
            :class="{ active: form.specialist_agent_ids.includes(a.id) }">
            <input type="checkbox" :value="a.id" v-model="form.specialist_agent_ids" style="display:none;" />
            {{ a.name }}
          </label>
        </div>
      </div>
      <label style="margin-top:12px; display:flex; align-items:center; gap:8px; cursor:pointer;">
        <input type="checkbox" v-model="form.finalizer_enabled" />
        <span class="glass-label" style="margin:0;">Enable Finalizer</span>
      </label>
      <button class="btn btn-primary" @click="saveWorkflow" style="margin-top:16px;">
        {{ editingId ? 'Update' : 'Create' }}
      </button>
    </div>

    <!-- Workflow List -->
    <div v-for="w in workflows" :key="w.id" class="glass-panel anim-fade-up" style="padding:16px; margin-top:12px;">
      <div class="wf-head">
        <div>
          <strong>{{ w.name }}</strong>
          <span class="badge badge-amber" style="margin-left:8px;">{{ w.type }}</span>
          <span class="badge badge-blue" style="margin-left:4px;">{{ w.specialist_agent_ids.length }} agents</span>
        </div>
        <div style="display:flex; gap:6px;">
          <button class="btn btn-sm" @click="editWorkflow(w)">Edit</button>
          <button class="btn btn-sm btn-danger" @click="deleteWorkflow(w.id)">Delete</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { api } from '../api.js'

const workflows = ref([])
const agents = ref([])
const templates = ref([])
const showForm = ref(false)
const editingId = ref(null)
const form = ref({ name: '', type: 'router_specialists', specialist_agent_ids: [], finalizer_enabled: true })

onMounted(async () => {
  try {
    const [w, a, t] = await Promise.all([api.listWorkflows(), api.listAgents(), api.getWorkflowTemplates()])
    workflows.value = w
    agents.value = a
    templates.value = t
  } catch { /* offline */ }
})

function createFromTemplate(t) {
  form.value = { name: '', type: t.type, specialist_agent_ids: [], finalizer_enabled: true }
  editingId.value = null
  showForm.value = true
}

function editWorkflow(w) {
  form.value = {
    name: w.name, type: w.type,
    specialist_agent_ids: [...w.specialist_agent_ids],
    finalizer_enabled: w.finalizer_enabled,
  }
  editingId.value = w.id
  showForm.value = true
}

async function saveWorkflow() {
  try {
    if (editingId.value) {
      const updated = await api.updateWorkflow(editingId.value, form.value)
      const idx = workflows.value.findIndex(w => w.id === editingId.value)
      if (idx >= 0) workflows.value[idx] = updated
    } else {
      const created = await api.createWorkflow(form.value)
      workflows.value.push(created)
    }
    editingId.value = null
    showForm.value = false
  } catch (e) { alert('Save failed: ' + e.message) }
}

async function deleteWorkflow(id) {
  if (!confirm('Delete this workflow?')) return
  try {
    await api.deleteWorkflow(id)
    workflows.value = workflows.value.filter(w => w.id !== id)
  } catch (e) { alert('Delete failed: ' + e.message) }
}
</script>

<style scoped>
.page { max-width: 800px; margin: 0 auto; padding: 24px 0; }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; }
.page-title { font-size: 1.5rem; font-weight: 700; }
.page-sub { color: var(--text-secondary); margin-top: 4px; font-size: 0.875rem; }
.template-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px; }
.template-card {
  padding: 12px;
  border: 1px solid var(--border-glass);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: all 0.2s;
}
.template-card:hover { border-color: var(--border-active); background: rgba(99, 160, 255, 0.05); }
.template-card p { color: var(--text-secondary); font-size: 0.8rem; margin: 4px 0 8px; }
.wf-head { display: flex; justify-content: space-between; align-items: center; }
.skill-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.skill-chip {
  padding: 4px 12px; border-radius: 99px; border: 1px solid var(--border-glass);
  font-size: 0.75rem; cursor: pointer; transition: all 0.2s; color: var(--text-secondary);
}
.skill-chip:hover { border-color: var(--border-active); }
.skill-chip.active { background: rgba(99, 160, 255, 0.15); border-color: var(--accent); color: var(--accent); }
</style>
