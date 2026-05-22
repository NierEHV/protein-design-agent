const BASE = '/api'

async function request(method, path, body) {
  const opts = {
    method,
    headers: { 'Content-Type': 'application/json' },
  }
  if (body) opts.body = JSON.stringify(body)
  const res = await fetch(`${BASE}${path}`, opts)
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || res.statusText)
  }
  return res.json()
}

export const api = {
  // Settings
  getSettings: () => request('GET', '/settings'),
  updateSettings: (data) => request('PUT', '/settings', data),

  // Agents
  listAgents: () => request('GET', '/agents'),
  createAgent: (data) => request('POST', '/agents', data),
  updateAgent: (id, data) => request('PUT', `/agents/${id}`, data),
  deleteAgent: (id) => request('DELETE', `/agents/${id}`),

  // Workflows
  listWorkflows: () => request('GET', '/workflows'),
  createWorkflow: (data) => request('POST', '/workflows', data),
  updateWorkflow: (id, data) => request('PUT', `/workflows/${id}`, data),
  deleteWorkflow: (id) => request('DELETE', `/workflows/${id}`),
  getWorkflowGraph: (id) => request('GET', `/workflows/${id}/graph`),
  getWorkflowTemplates: () => request('GET', '/workflow-templates'),

  // Skills
  listSkills: () => request('GET', '/skills'),

  // Runs
  runWorkflow: (data) => request('POST', '/runs', data),

  // Conversations
  listConversations: (workflowId) =>
    request('GET', `/conversations${workflowId ? `?workflow_id=${workflowId}` : ''}`),
  getConversation: (id) => request('GET', `/conversations/${id}`),
  deleteConversation: (id) => request('DELETE', `/conversations/${id}`),
}

export function streamRun(workflowId, userInput, conversationId, { onTrace, onFinal, onError, onEnd }) {
  const body = JSON.stringify({
    workflow_id: workflowId,
    user_input: userInput,
    conversation_id: conversationId || null,
  })

  fetch(`${BASE}/runs/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body,
  }).then(async (response) => {
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })

      const parts = buffer.split('\n\n')
      buffer = parts.pop() || ''

      for (const part of parts) {
        const eventMatch = part.match(/^event: (\w+)/m)
        const dataMatch = part.match(/^data: (.+)$/m)
        if (!eventMatch || !dataMatch) continue

        const eventName = eventMatch[1]
        let data = null
        try { data = JSON.parse(dataMatch[1]) } catch { continue }

        switch (eventName) {
          case 'trace': onTrace?.(data); break
          case 'final': onFinal?.(data); break
          case 'error': onError?.(data); break
          case 'end': onEnd?.(); break
        }
      }
    }
    onEnd?.()
  }).catch((err) => {
    onError?.({ message: err.message })
    onEnd?.()
  })
}
