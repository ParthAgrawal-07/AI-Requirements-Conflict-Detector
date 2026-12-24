import type { GraphEdge, GraphNode } from "./api";

/** The requirement ``id``, what it is related to within ``depth`` steps, and the relationships
 *  among them. Direction does not matter: what depends on it counts as much as what it needs. */
export function neighbourhood(
  nodes: readonly GraphNode[],
  edges: readonly GraphEdge[],
  id: string,
  depth: number,
): { nodes: GraphNode[]; edges: GraphEdge[] } {
  const known = new Set(nodes.map((node) => node.id));
  const near = new Set(known.has(id) ? [id] : []);
  for (let step = 0; step < depth; step += 1) {
    const reached = new Set<string>();
    for (const edge of edges) {
      if (near.has(edge.source) && known.has(edge.target)) reached.add(edge.target);
      if (near.has(edge.target) && known.has(edge.source)) reached.add(edge.source);
    }
    reached.forEach((other) => near.add(other)); // only after the step, or one step would run on
  }
  return {
    nodes: nodes.filter((node) => near.has(node.id)),
    edges: edges.filter((edge) => near.has(edge.source) && near.has(edge.target)),
  };
}
