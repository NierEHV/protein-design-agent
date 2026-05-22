<template>
  <div class="app-shell">
    <nav class="nav-bar glass-panel">
      <div class="nav-brand">
        <span class="brand-icon">🧬</span>
        <span class="brand-text">Protein Design Agent</span>
      </div>
      <div class="nav-links">
        <router-link to="/" class="nav-link" exact-active-class="nav-link--active">
          <span>🎮</span> Playground
        </router-link>
        <router-link to="/agents" class="nav-link" active-class="nav-link--active">
          <span>🤖</span> Agents
        </router-link>
        <router-link to="/workflows" class="nav-link" active-class="nav-link--active">
          <span>🔀</span> Workflows
        </router-link>
        <router-link to="/settings" class="nav-link" active-class="nav-link--active">
          <span>⚙️</span> Settings
        </router-link>
      </div>
      <div class="nav-status">
        <span class="status-dot" :class="{ 'status-dot--on': connected }"></span>
        <span class="status-text">{{ connected ? 'API Online' : 'Connecting...' }}</span>
      </div>
    </nav>
    <main class="main-content">
      <router-view />
    </main>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { api } from './api.js'

const connected = ref(false)

onMounted(async () => {
  try {
    await api.listAgents()
    connected.value = true
  } catch {
    connected.value = false
  }
})
</script>

<style scoped>
.app-shell {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
}

.nav-bar {
  display: flex;
  align-items: center;
  gap: 24px;
  padding: 10px 24px;
  margin: 12px 16px 0;
  border-radius: 14px;
  position: sticky;
  top: 12px;
  z-index: 100;
}

.nav-brand {
  display: flex;
  align-items: center;
  gap: 8px;
}
.brand-icon { font-size: 1.4rem; }
.brand-text { font-weight: 700; font-size: 1rem; letter-spacing: -0.01em; }

.nav-links { display: flex; gap: 4px; flex: 1; }
.nav-link {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  border-radius: 8px;
  color: var(--text-secondary);
  text-decoration: none;
  font-size: 0.85rem;
  transition: all 0.2s;
}
.nav-link:hover { background: rgba(255,255,255,0.04); color: var(--text-primary); }
.nav-link--active { background: rgba(99, 160, 255, 0.12); color: var(--accent); }

.nav-status {
  display: flex;
  align-items: center;
  gap: 6px;
}
.status-dot {
  width: 8px; height: 8px;
  border-radius: 50%;
  background: var(--accent-red);
  transition: background 0.3s;
}
.status-dot--on { background: var(--accent-green); }
.status-text { font-size: 0.75rem; color: var(--text-muted); }

.main-content {
  flex: 1;
  padding: 16px;
  display: flex;
  flex-direction: column;
}
</style>
