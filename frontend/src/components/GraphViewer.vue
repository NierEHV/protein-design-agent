<template>
  <div class="graph-viewer">
    <svg :viewBox="viewBox" class="graph-svg">
      <!-- Edges -->
      <g v-for="(edge, i) in edges" :key="'e'+i">
        <line
          :x1="nodePos[edge.source]?.x" :y1="nodePos[edge.source]?.y"
          :x2="nodePos[edge.target]?.x" :y2="nodePos[edge.target]?.y"
          :class="['graph-edge', { active: edge.source === activeNodeId || edge.target === activeNodeId }]"
        />
        <text v-if="edge.label"
          :x="(nodePos[edge.source]?.x + nodePos[edge.target]?.x) / 2"
          :y="(nodePos[edge.source]?.y + nodePos[edge.target]?.y) / 2 - 6"
          class="edge-label">{{ edge.label }}</text>
      </g>
      <!-- Nodes -->
      <g v-for="node in nodes" :key="node.id" :transform="'translate(' + (nodePos[node.id]?.x || 0) + ',' + (nodePos[node.id]?.y || 0) + ')'">
        <rect :width="nodeWidth" :height="nodeHeight" :rx="rx(node.kind)"
          :class="['graph-node', node.kind, { active: node.id === activeNodeId }]" />
        <text :x="nodeWidth/2" :y="nodeHeight/2" class="node-label" text-anchor="middle" dy="0.35em">
          {{ node.label }}
        </text>
      </g>
    </svg>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  graph: { type: Object, default: () => ({ nodes: [], edges: [] }) },
  activeNode: { type: String, default: null },
})

const activeNodeId = computed(() => props.activeNode)
const nodes = computed(() => props.graph?.nodes || [])
const edges = computed(() => props.graph?.edges || [])

const nodeWidth = 120
const nodeHeight = 36
const viewBox = computed(() => {
  const count = nodes.value.length
  const rows = Math.ceil(count / 2)
  return `0 0 ${280} ${Math.max(rows * 70 + 40, 300)}`
})

const nodePos = computed(() => {
  const pos = {}
  nodes.value.forEach((n, i) => {
    const col = i % 2
    const row = Math.floor(i / 2)
    pos[n.id] = {
      x: col ? 140 - nodeWidth / 2 : 20 - nodeWidth / 2,
      y: 20 + row * 70,
    }
    // Center single-node columns
    if (nodes.value.length <= 2) {
      pos[n.id].x = 140 - nodeWidth / 2
    }
  })
  return pos
})

function rx(kind) {
  if (kind === 'start' || kind === 'end') return 18
  return 8
}
</script>

<style scoped>
.graph-viewer { flex: 1; overflow: hidden; padding: 8px; }
.graph-svg { width: 100%; height: 100%; }

.graph-node {
  fill: rgba(20, 25, 50, 0.85);
  stroke: rgba(255,255,255,0.12);
  stroke-width: 1.5;
  transition: all 0.3s;
}
.graph-node.start, .graph-node.end { fill: rgba(99, 160, 255, 0.12); stroke: rgba(99, 160, 255, 0.4); }
.graph-node.agent { fill: rgba(74, 222, 128, 0.08); stroke: rgba(74, 222, 128, 0.25); }
.graph-node.final { fill: rgba(251, 191, 36, 0.08); stroke: rgba(251, 191, 36, 0.25); }
.graph-node.active { stroke: var(--accent); stroke-width: 2; filter: drop-shadow(0 0 6px var(--accent-glow)); }

.node-label {
  fill: var(--text-primary);
  font-size: 10px;
  pointer-events: none;
  font-weight: 500;
}

.graph-edge {
  stroke: rgba(255,255,255,0.1);
  stroke-width: 1.5;
  marker-end: url(#arrowhead);
}
.graph-edge.active { stroke: var(--accent); stroke-width: 2; }

.edge-label {
  fill: var(--text-muted);
  font-size: 8px;
  text-anchor: middle;
}
</style>
