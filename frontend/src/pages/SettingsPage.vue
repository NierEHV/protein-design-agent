<template>
  <div class="page">
    <h1 class="page-title">⚙️ Model Settings</h1>
    <p class="page-sub">Configure LLM providers with OpenAI-compatible APIs.</p>

    <div class="glass-panel" style="padding:20px; margin-top:16px;">
      <div v-for="(profile, i) in profiles" :key="i" class="profile-card">
        <div class="profile-header">
          <input v-model="profile.name" class="glass-input" style="flex:1; font-weight:600;" placeholder="Profile Name" />
          <span class="badge" :class="profile.id === activeId ? 'badge-green' : 'badge-blue'">
            {{ profile.id === activeId ? 'Active' : 'Inactive' }}
          </span>
          <button v-if="profile.id !== activeId" class="btn btn-sm btn-primary" @click="setActive(profile.id)">
            Activate
          </button>
        </div>
        <div class="form-grid">
          <div>
            <label class="glass-label">Provider</label>
            <select v-model="profile.provider" class="glass-select">
              <option value="custom">Custom (OpenAI Compatible)</option>
              <option value="openai">OpenAI</option>
              <option value="deepseek">DeepSeek</option>
              <option value="siliconflow">SiliconFlow</option>
            </select>
          </div>
          <div>
            <label class="glass-label">Model</label>
            <input v-model="profile.model" class="glass-input" placeholder="gpt-4o-mini" />
          </div>
          <div>
            <label class="glass-label">Base URL</label>
            <input v-model="profile.base_url" class="glass-input" placeholder="https://api.openai.com/v1" />
          </div>
          <div>
            <label class="glass-label">API Key</label>
            <input v-model="profile.api_key" type="password" class="glass-input" placeholder="sk-..." />
          </div>
        </div>
        <div class="profile-actions">
          <button class="btn btn-danger btn-sm" @click="removeProfile(i)">Delete</button>
        </div>
      </div>

      <button class="btn" @click="addProfile" style="margin-top:12px;">+ Add Profile</button>
      <button class="btn btn-primary" @click="save" style="margin-top:12px; margin-left:8px;">Save All</button>
      <span v-if="saved" style="color:var(--accent-green); margin-left:12px; font-size:0.85rem;">Saved!</span>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { api } from '../api.js'

const profiles = ref([])
const activeId = ref(null)
const saved = ref(false)

onMounted(async () => {
  try {
    const s = await api.getSettings()
    profiles.value = s.model_profiles || []
    activeId.value = s.active_model_profile_id
  } catch { /* offline */ }
})

function addProfile() {
  profiles.value.push({
    id: 'profile_' + Date.now(),
    provider: 'custom',
    name: 'New Profile',
    api_key: '',
    base_url: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
  })
}

function removeProfile(i) { profiles.value.splice(i, 1) }
function setActive(id) { activeId.value = id }

async function save() {
  try {
    await api.updateSettings({
      model_profiles: profiles.value,
      active_model_profile_id: activeId.value,
      env_vars: [],
      env_path: '',
    })
    saved.value = true
    setTimeout(() => (saved.value = false), 2000)
  } catch (e) { alert('Save failed: ' + e.message) }
}
</script>

<style scoped>
.page { max-width: 800px; margin: 0 auto; padding: 24px 0; }
.page-title { font-size: 1.5rem; font-weight: 700; }
.page-sub { color: var(--text-secondary); margin-top: 4px; font-size: 0.875rem; }
.profile-card {
  padding: 16px;
  margin-bottom: 12px;
  background: rgba(255,255,255,0.02);
  border: 1px solid var(--border-glass);
  border-radius: var(--radius-sm);
}
.profile-header {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}
.form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-bottom: 8px;
}
.profile-actions { display: flex; justify-content: flex-end; }
</style>
