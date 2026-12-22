// The service map: a picture of the real system that lights up as a digest moves through it.
// Every movement comes from a health check or an event streamed by the agent.

const EDGES = [
  ["gateway", "redis"], ["gateway", "agent"], ["agent", "model"],
  ["agent", "news"], ["agent", "rag"], ["agent", "summarizer"], ["agent", "sentiment"],
];
const mapBody = document.querySelector("#map-body");
const wires = document.querySelector("#wires");
const nodeEl = (id) => mapBody.querySelector(`[data-node="${id}"]`);
const wireEl = (from, to) => wires.querySelector(`[data-wire="${from}-${to}"]`);

wires.innerHTML = EDGES.map(([from, to]) =>
  `<g data-wire="${from}-${to}"><path class="base" pathLength="100"/><path class="flow" pathLength="100"/></g>`).join("");

// Curves follow the boxes, so the same map works side by side on a desktop and stacked on a phone.
function drawWires() {
  const frame = mapBody.getBoundingClientRect();
  if (!frame.width) return;
  EDGES.forEach(([from, to]) => {
    const a = nodeEl(from).getBoundingClientRect();
    const b = nodeEl(to).getBoundingClientRect();
    let path;
    if (b.left > a.right) {
      const [x1, y1] = [a.right - frame.left, a.top + a.height / 2 - frame.top];
      const [x2, y2] = [b.left - frame.left, b.top + b.height / 2 - frame.top];
      const bend = (x2 - x1) / 2;
      path = `M${x1} ${y1}C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`;
    } else {
      const x = a.left + a.width / 2 - frame.left;
      const down = b.top > a.top;
      path = `M${x} ${(down ? a.bottom : a.top) - frame.top}L${x} ${(down ? b.top : b.bottom) - frame.top}`;
    }
    wireEl(from, to).querySelectorAll("path").forEach((p) => p.setAttribute("d", path));
  });
}
new ResizeObserver(drawWires).observe(mapBody);

function setNode(id, state, caption, time = "") {
  const node = nodeEl(id);
  node.classList.remove("running", "done");
  if (state) node.classList.add(state);
  const text = node.querySelector(".caption");
  text.textContent = caption ?? t(text.dataset.role);
  node.querySelector(".node-time").textContent = time;
}

function setWire(from, to, state) {
  wireEl(from, to).setAttribute("class", state);
}

function resetMap() {
  mapBody.querySelectorAll(".node").forEach((node) => setNode(node.dataset.node, ""));
  EDGES.forEach(([from, to]) => setWire(from, to, ""));
}

function setMapHead(title, note) {
  document.querySelector("#map-title").textContent = title;
  document.querySelector("#map-note").textContent = note;
}
