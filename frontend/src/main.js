import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import SettingsPage from './pages/SettingsPage.vue'
import AgentsPage from './pages/AgentsPage.vue'
import WorkflowsPage from './pages/WorkflowsPage.vue'
import PlaygroundPage from './pages/PlaygroundPage.vue'

const routes = [
  { path: '/', name: 'Playground', component: PlaygroundPage },
  { path: '/playground', redirect: '/' },
  { path: '/settings', name: 'Settings', component: SettingsPage },
  { path: '/agents', name: 'Agents', component: AgentsPage },
  { path: '/workflows', name: 'Workflows', component: WorkflowsPage },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

createApp(App).use(router).mount('#app')
