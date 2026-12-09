const SVG_NS = "http://www.w3.org/2000/svg";
const elements = {
  capacity: document.querySelector("#capacity"),
  algorithm: document.querySelector("#algorithm"),
  randomEvents: document.querySelector("#random-events"),
  start: document.querySelector("#start-button"),
  pause: document.querySelector("#pause-button"),
  step: document.querySelector("#step-button"),
  continue: document.querySelector("#continue-button"),
  restart: document.querySelector("#restart-button"),
  speed: document.querySelector("#speed-select"),
  spawnType: document.querySelector("#spawn-select"),
  spawn: document.querySelector("#spawn-button"),
  compare: document.querySelector("#compare-button"),
  mainMenu: document.querySelector("#main-menu-button"),
  status: document.querySelector("#status-pill"),
  stepNumber: document.querySelector("#step-number"),
  stageName: document.querySelector("#stage-name"),
  algorithmName: document.querySelector("#algorithm-name"),
  spawned: document.querySelector("#spawned-count"),
  total: document.querySelector("#total-count"),
  progressValue: document.querySelector("#progress-value"),
  progressBar: document.querySelector("#progress-bar"),
  progressFill: document.querySelector("#progress-fill"),
  tableBody: document.querySelector("#passenger-rows"),
  tableScroll: document.querySelector("#table-scroll"),
  queueCount: document.querySelector("#queue-count"),
  eventCount: document.querySelector("#event-count"),
  eventList: document.querySelector("#event-list"),
  entities: document.querySelector("#moving-entities"),
  tooltip: document.querySelector("#entity-tooltip"),
  toast: document.querySelector("#toast"),
  compareDialog: document.querySelector("#compare-dialog"),
  comparisonRows: document.querySelector("#comparison-rows"),
  baggageView: document.querySelector("#baggage-visualization"),
  bagBufferCount: document.querySelector("#bag-buffer-count"),
  bagProducerState: document.querySelector("#bag-producer-state"),
  bagConsumerState: document.querySelector("#bag-consumer-state"),
  bagMutexState: document.querySelector("#bag-mutex-state"),
  bagBufferSlots: document.querySelector("#bag-buffer-slots"),
  bagEmptySlots: document.querySelector("#bag-empty-slots"),
  bagAvailableItems: document.querySelector("#bag-available-items"),
  raceView: document.querySelector("#race-visualization"),
  racePhase: document.querySelector("#race-phase"),
  boardG1Value: document.querySelector("#board-g1-value"),
  raceMutexState: document.querySelector("#race-mutex-state"),
  raceProcesses: document.querySelector("#race-processes"),
  raceActual: document.querySelector("#race-actual"),
  raceMutexResult: document.querySelector("#race-mutex-result"),
  baggageDialog: document.querySelector("#baggage-dialog"),
  raceDialog: document.querySelector("#race-dialog"),
  popupProducerNode: document.querySelector("#popup-producer-node"),
  popupConsumerNode: document.querySelector("#popup-consumer-node"),
  popupProducerState: document.querySelector("#popup-producer-state"),
  popupConsumerState: document.querySelector("#popup-consumer-state"),
  popupBufferSlots: document.querySelector("#popup-buffer-slots"),
  popupBaggageEntities: document.querySelector("#popup-baggage-entities"),
  popupDestinationCount: document.querySelector("#popup-destination-count"),
  popupBaggageSync: document.querySelector("#popup-baggage-sync"),
  popupBaggageSummary: document.querySelector("#popup-baggage-summary"),
  popupBaggageEvents: document.querySelector("#popup-baggage-events"),
  popupProcessA: document.querySelector("#popup-process-a"),
  popupProcessB: document.querySelector("#popup-process-b"),
  popupG1Field: document.querySelector("#popup-g1-field"),
  popupG1Value: document.querySelector("#popup-g1-value"),
  popupG2Value: document.querySelector("#popup-g2-value"),
  popupG3Value: document.querySelector("#popup-g3-value"),
  popupLockVisual: document.querySelector("#popup-lock-visual"),
  popupRaceSync: document.querySelector("#popup-race-sync"),
  popupRaceActual: document.querySelector("#popup-race-actual"),
  popupMutexActual: document.querySelector("#popup-mutex-actual"),
  popupRaceEvents: document.querySelector("#popup-race-events"),
};

const airportLayout = JSON.parse(document.querySelector("#airport-layout-data").textContent);
let currentState = null;
let toastTimer = null;
let pollTimer = null;
let renderedPassengerSignature = null;
let renderedEventSignature = null;
const rowNodes = new Map();
const entityNodes = new Map();
const passengerMotions = new WeakMap();
const activePassengerMotions = new Set();
let passengerAnimationFrame = null;

function routeLength(waypoints) {
  return waypoints.slice(1).reduce(
    (distance, point, index) =>
      distance +
      Math.abs(point[0] - waypoints[index][0]) +
      Math.abs(point[1] - waypoints[index][1]),
    0,
  );
}

function routeProgress(waypoints, currentPosition, nextWaypointIndex) {
  if (nextWaypointIndex >= waypoints.length) return routeLength(waypoints);
  const segmentStartIndex = Math.max(0, nextWaypointIndex - 1);
  let distance = 0;
  for (let index = 0; index < segmentStartIndex; index += 1) {
    distance +=
      Math.abs(waypoints[index + 1][0] - waypoints[index][0]) +
      Math.abs(waypoints[index + 1][1] - waypoints[index][1]);
  }
  const segmentStart = waypoints[segmentStartIndex];
  return distance +
    Math.abs(currentPosition[0] - segmentStart[0]) +
    Math.abs(currentPosition[1] - segmentStart[1]);
}

function positionAlongRoute(waypoints, distance) {
  let remaining = distance;
  for (let index = 0; index < waypoints.length - 1; index += 1) {
    const start = waypoints[index];
    const end = waypoints[index + 1];
    const segmentLength = Math.abs(end[0] - start[0]) + Math.abs(end[1] - start[1]);
    if (remaining <= segmentLength || index === waypoints.length - 2) {
      const progress = segmentLength === 0 ? 1 : Math.min(1, remaining / segmentLength);
      return [
        start[0] + (end[0] - start[0]) * progress,
        start[1] + (end[1] - start[1]) * progress,
      ];
    }
    remaining -= segmentLength;
  }
  return waypoints[waypoints.length - 1];
}

function schedulePassengerAnimation() {
  if (passengerAnimationFrame === null && activePassengerMotions.size) {
    passengerAnimationFrame = window.requestAnimationFrame(animatePassengerMotions);
  }
}

function animatePassengerMotions(timestamp) {
  passengerAnimationFrame = null;
  for (const node of activePassengerMotions) {
    const motion = passengerMotions.get(node);
    if (!motion) {
      activePassengerMotions.delete(node);
      continue;
    }
    const elapsed = Math.max(0, (timestamp - motion.lastTimestamp) / 1000);
    motion.lastTimestamp = timestamp;
    if (motion.speed > 0) {
      motion.progress = Math.min(
        motion.targetProgress,
        motion.progress + motion.speed * elapsed,
      );
      const position = positionAlongRoute(motion.waypoints, motion.progress);
      motion.position = position;
      node.setAttribute("transform", `translate(${position[0]} ${position[1]})`);
      if (motion.progress >= motion.targetProgress - 0.01) {
        motion.position = motion.targetPosition;
        node.setAttribute(
          "transform",
          `translate(${motion.targetPosition[0]} ${motion.targetPosition[1]})`,
        );
        activePassengerMotions.delete(node);
      }
    }
  }
  schedulePassengerAnimation();
}

function updatePassengerMotion(node, entity, speed, trialStatus, isNewNode) {
  const movement = entity.movement;
  const currentPosition = movement?.current_position || [entity.x, entity.y];
  const waypoints = movement?.waypoints || [];
  node.style.transition = "none";
  if (waypoints.length < 2) {
    activePassengerMotions.delete(node);
    node.setAttribute("transform", `translate(${currentPosition[0]} ${currentPosition[1]})`);
    passengerMotions.set(node, {
      routeId: movement?.route_id,
      position: currentPosition,
      waypoints,
    });
    return;
  }

  const serverProgress = Math.min(
    routeLength(waypoints),
    routeProgress(waypoints, currentPosition, movement.waypoint_index),
  );
  const previous = passengerMotions.get(node);
  let motion;
  if (isNewNode || !previous || previous.routeId !== movement.route_id) {
    const startPosition = isNewNode ? currentPosition : previous?.position || waypoints[0];
    const atRouteStart =
      Math.abs(startPosition[0] - waypoints[0][0]) < 0.1 &&
      Math.abs(startPosition[1] - waypoints[0][1]) < 0.1;
    const startProgress = atRouteStart ? 0 : serverProgress;
    motion = {
      routeId: movement.route_id,
      waypoints,
      progress: startProgress,
      targetProgress: serverProgress,
      targetPosition: currentPosition,
      position: atRouteStart ? waypoints[0] : currentPosition,
      speed: isNewNode || trialStatus === "PAUSED" ? 0 : movement.speed * speed,
      lastTimestamp: performance.now(),
    };
    passengerMotions.set(node, motion);
    node.setAttribute(
      "transform",
      `translate(${motion.position[0]} ${motion.position[1]})`,
    );
  } else {
    motion = previous;
    motion.waypoints = waypoints;
    motion.targetProgress = Math.max(motion.progress, serverProgress);
    motion.targetPosition = currentPosition;
    motion.speed = trialStatus === "PAUSED" ? 0 : movement.speed * speed;
    motion.lastTimestamp = performance.now();
  }

  if (motion.progress < motion.targetProgress && motion.speed > 0) {
    activePassengerMotions.add(node);
    schedulePassengerAnimation();
  } else {
    activePassengerMotions.delete(node);
  }
}

function showToast(message, success = false) {
  elements.toast.textContent = message;
  elements.toast.classList.toggle("success", success);
  elements.toast.classList.add("visible");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => elements.toast.classList.remove("visible"), 3300);
}

async function requestJson(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error("The simulation server returned an unreadable response.");
  }
  if (!response.ok || !payload.ok) {
    throw new Error(payload.error || `Request failed (${response.status}).`);
  }
  return payload;
}

async function post(path, body = {}) {
  return requestJson(path, { method: "POST", body: JSON.stringify(body) });
}

function statusClass(status) {
  if (status === "Currently Serving" || status.startsWith("Moving to ") || status === "Serving") return "current";
  if (["Completed", "Loaded", "On board", "Departed"].includes(status)) return "done";
  if (status === "Blocked") return "blocked";
  return "waiting";
}

function addCell(row, className = "") {
  const cell = document.createElement("td");
  if (className) cell.className = className;
  row.append(cell);
  return cell;
}

function createPassengerRow(passenger) {
  const row = document.createElement("tr");
  row.dataset.entityId = passenger.passenger_id;
  row.tabIndex = 0;
  const cells = [
    addCell(row, "order-cell"),
    addCell(row, "id-cell"),
    addCell(row),
    addCell(row),
    addCell(row),
  ];
  cells[4].append(document.createElement("span"));
  row.addEventListener("click", () => selectEntity(passenger.passenger_id));
  row.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      selectEntity(passenger.passenger_id);
    }
  });
  rowNodes.set(passenger.passenger_id, { row, cells });
  return row;
}

function renderPassengers(passengers, selectedId) {
  const ids = new Set(passengers.map((passenger) => passenger.passenger_id));
  const signature = passengers.map((passenger) => passenger.passenger_id).join("|");
  const mustRebuild = signature !== renderedPassengerSignature;
  if (mustRebuild) {
    const scrollTop = elements.tableScroll.scrollTop;
    rowNodes.clear();
    elements.tableBody.replaceChildren();
    if (!passengers.length) {
      const empty = document.createElement("tr");
      empty.className = "empty-row";
      const cell = addCell(empty);
      cell.colSpan = 5;
      cell.textContent = "Start a simulation to load passengers.";
      elements.tableBody.append(empty);
    } else {
      passengers.forEach((passenger) => {
        elements.tableBody.append(createPassengerRow(passenger));
      });
    }
    elements.tableScroll.scrollTop = scrollTop;
    renderedPassengerSignature = signature;
  }

  for (const passenger of passengers) {
    let node = rowNodes.get(passenger.passenger_id);
    if (!node) {
      node = { row: elements.tableBody.querySelector(`[data-entity-id="${passenger.passenger_id}"]`), cells: [] };
      if (node.row) node.cells = [...node.row.cells];
      rowNodes.set(passenger.passenger_id, node);
    }
    if (!node.row || node.cells.length < 5) continue;
    const status = passenger.service_status;
    node.row.classList.toggle("current-row", status === "Currently Serving" || status.startsWith("Moving to "));
    node.row.classList.toggle("completed-row", status === "Completed" || status === "Loaded");
    node.row.classList.toggle("selected-row", passenger.passenger_id === selectedId);
    node.cells[0].textContent = passenger.service_order ?? (passenger.queue_position ? `Q${passenger.queue_position}` : "—");
    node.cells[1].textContent = passenger.passenger_id;
    node.cells[2].textContent = `${Number(passenger.arrival_time).toFixed(1)} s`;
    const waitingCell = node.cells[3];
    waitingCell.className = "";
    if (passenger.waiting_time === null || passenger.waiting_time === undefined) {
      waitingCell.textContent = "—";
    } else {
      const live = status.startsWith("Waiting");
      waitingCell.className = live ? "waiting-live" : "waiting-final";
      waitingCell.textContent = `${Number(passenger.waiting_time).toFixed(1)} s${live ? " live" : ""}`;
    }
    const statusElement = node.cells[4].firstElementChild;
    statusElement.className = `status-label ${statusClass(status)}`;
    statusElement.textContent = status;
  }
  elements.queueCount.textContent = `${passengers.length} ${passengers.length === 1 ? "row" : "rows"}`;
}

function svgElement(name, attributes = {}) {
  const node = document.createElementNS(SVG_NS, name);
  Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, value));
  return node;
}

function createPassengerGlyph(entity) {
  const group = svgElement("g", {
    class: "entity passenger-entity",
    tabindex: "0",
    role: "button",
    "aria-label": `${entity.id}, ${entity.passenger_class.toLowerCase()} passenger`,
    "data-entity-id": entity.id,
  });
  group.append(svgElement("circle", { class: "selection-ring", cx: 0, cy: -2, r: 15 }));
  const figure = svgElement("g", { transform: "scale(.72)" });
  figure.append(svgElement("line", { x1: -3, y1: 5, x2: -5, y2: 12, stroke: "#35465f", "stroke-width": 2, "stroke-linecap": "round" }));
  figure.append(svgElement("line", { x1: 3, y1: 5, x2: 5, y2: 12, stroke: "#35465f", "stroke-width": 2, "stroke-linecap": "round" }));
  figure.append(svgElement("rect", {
    class: "body",
    x: -5,
    y: -3,
    width: 10,
    height: 11,
    rx: 4,
    fill: entity.outfit?.top_colour || "#3974c6",
  }));
  figure.append(svgElement("circle", { class: "head", cx: 0, cy: -9, r: 4.7, fill: "#f0c7a6" }));
  if (entity.passenger_class === "CREW") {
    figure.append(svgElement("path", { d: "M-5-10Q0-17 5-10Z", fill: "#df8a34" }));
  }
  const label = svgElement("text", { class: "entity-label", x: 0, y: 23 });
  label.textContent = entity.id;
  figure.append(label);
  group.append(figure);
  group.addEventListener("click", () => selectEntity(entity.id));
  group.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      selectEntity(entity.id);
    }
  });
  group.addEventListener("mouseenter", () => showEntityTooltip(entity));
  group.addEventListener("mouseleave", hideEntityTooltip);
  group.addEventListener("focus", () => showEntityTooltip(entity));
  group.addEventListener("blur", hideEntityTooltip);
  return group;
}

function createAircraftGlyph(entity) {
  const group = svgElement("g", {
    class: `entity aircraft-entity ${entity.aircraft_type.toLowerCase()}`,
    tabindex: "0",
    role: "button",
    "aria-label": `${entity.id}, ${entity.aircraft_type.toLowerCase()} aircraft, ${entity.status.toLowerCase()}`,
    "data-entity-id": entity.id,
  });
  group.append(svgElement("circle", { class: "selection-ring", cx: 0, cy: 0, r: 23 }));
  const plane = svgElement("use", { href: "#plane-shape", transform: "scale(.55)" });
  group.append(plane);
  const label = svgElement("text", { class: "entity-label", x: 0, y: 25 });
  label.textContent = entity.id;
  group.append(label);
  group.addEventListener("click", () => selectEntity(entity.id));
  group.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      selectEntity(entity.id);
    }
  });
  group.addEventListener("mouseenter", () => showEntityTooltip(entity));
  group.addEventListener("mouseleave", hideEntityTooltip);
  return group;
}

function createStaffGlyph(entity) {
  const group = svgElement("g", {
    class: "entity staff-entity",
    tabindex: "0",
    role: "button",
    "aria-label": `${entity.id}, ${entity.role}`,
    "data-entity-id": entity.id,
  });
  group.append(svgElement("circle", { class: "selection-ring", cx: 0, cy: -2, r: 14 }));
  group.append(svgElement("line", { x1: -3, y1: 5, x2: -4, y2: 11, stroke: "#35465f", "stroke-width": 2, "stroke-linecap": "round" }));
  group.append(svgElement("line", { x1: 3, y1: 5, x2: 4, y2: 11, stroke: "#35465f", "stroke-width": 2, "stroke-linecap": "round" }));
  group.append(svgElement("rect", {
    class: "body",
    x: -5,
    y: -3,
    width: 10,
    height: 11,
    rx: 4,
    fill: entity.outfit?.top_colour || "#3aa876",
  }));
  group.append(svgElement("circle", { class: "head", cx: 0, cy: -9, r: 4.7, fill: "#f0c7a6" }));
  group.append(svgElement("path", { d: "M-5-10Q0-17 5-10Z", fill: "#315447" }));
  const label = svgElement("text", { class: "entity-label", x: 0, y: 21 });
  label.textContent = entity.id;
  group.append(label);
  group.addEventListener("click", () => selectEntity(entity.id));
  group.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      selectEntity(entity.id);
    }
  });
  group.addEventListener("mouseenter", () => showEntityTooltip(entity));
  group.addEventListener("mouseleave", hideEntityTooltip);
  return group;
}

function createBagGlyph(entity) {
  const group = svgElement("g", {
    class: "entity bag-entity",
    tabindex: "0",
    role: "button",
    "aria-label": `${entity.id}, baggage ${entity.status.toLowerCase()}`,
    "data-entity-id": entity.id,
  });
  group.append(svgElement("circle", { class: "selection-ring", cx: 0, cy: 0, r: 12 }));
  group.append(svgElement("rect", { x: -6, y: -5, width: 12, height: 10, rx: 2, fill: "#bd7c42", stroke: "#79522f", "stroke-width": 1 }));
  group.append(svgElement("path", { d: "M-3-5v-3h6v3", fill: "none", stroke: "#79522f", "stroke-width": 1.2 }));
  const label = svgElement("text", { class: "entity-label", x: 0, y: 17 });
  label.textContent = entity.id;
  group.append(label);
  group.addEventListener("click", () => selectEntity(entity.id));
  group.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      selectEntity(entity.id);
    }
  });
  group.addEventListener("mouseenter", () => showEntityTooltip(entity));
  group.addEventListener("mouseleave", hideEntityTooltip);
  return group;
}

function showEntityTooltip(entity) {
  elements.tooltip.setAttribute("visibility", "visible");
  elements.tooltip.setAttribute("transform", `translate(${Math.min(entity.x + 14, 830)} ${Math.max(entity.y - 37, 8)})`);
  elements.tooltip.querySelector("text").textContent = `${entity.id} · ${entity.status || entity.role || "Staff"}`;
}

function hideEntityTooltip() {
  elements.tooltip.setAttribute("visibility", "hidden");
}

function renderEntities(entities, selectedId, trialStatus, speed) {
  const hiddenStaffIds = new Set(["S004", "S005", "S007"]);
  const visibleEntities = entities.filter(
    (entity) => entity.visible !== false && !hiddenStaffIds.has(entity.id),
  );
  const visibleIds = new Set(visibleEntities.map((entity) => entity.id));
  for (const [entityId, node] of entityNodes) {
    if (!visibleIds.has(entityId)) {
      node.remove();
      entityNodes.delete(entityId);
      activePassengerMotions.delete(node);
    }
  }
  for (const entity of visibleEntities) {
    let node = entityNodes.get(entity.id);
    let isNewNode = false;
    if (!node) {
      isNewNode = true;
      if (entity.kind === "aircraft") node = createAircraftGlyph(entity);
      else if (entity.kind === "staff") node = createStaffGlyph(entity);
      else if (entity.kind === "bag") node = createBagGlyph(entity);
      else node = createPassengerGlyph(entity);
      elements.entities.append(node);
      entityNodes.set(entity.id, node);
    }
    node.classList.toggle("selected", entity.id === selectedId);
    if (entity.kind === "passenger") {
      updatePassengerMotion(node, entity, speed, trialStatus, isNewNode);
      node.classList.toggle("moving", entity.movement_state === "walking");
      node.classList.toggle("motion-paused", trialStatus === "PAUSED");
      node.dataset.direction = entity.movement?.direction || "";
      node.classList.toggle(
        "processing",
        ["CHECKIN_PROCESSING", "SECURITY_PROCESSING", "BOARDING"].includes(entity.status),
      );
    } else {
      node.setAttribute("transform", `translate(${entity.x} ${entity.y})`);
    }
    let ariaLabel;
    if (entity.kind === "aircraft") {
      ariaLabel = `${entity.id}, ${entity.aircraft_type.toLowerCase()} aircraft, ${entity.status.toLowerCase()}`;
    } else if (entity.kind === "staff") {
      ariaLabel = `${entity.id}, ${entity.role}`;
    } else if (entity.kind === "bag") {
      ariaLabel = `${entity.id}, baggage ${entity.status.toLowerCase()}`;
    } else {
      ariaLabel = `${entity.id}, ${entity.passenger_class.toLowerCase()} passenger, ${entity.status.toLowerCase()}`;
    }
    node.setAttribute("aria-label", ariaLabel);
    if (entity.kind === "aircraft") {
      node.classList.toggle("emergency", entity.aircraft_type === "EMERGENCY");
      node.classList.toggle("medical", entity.aircraft_type === "MEDICAL");
      node.classList.toggle("cargo", entity.aircraft_type === "CARGO");
    }
  }
}

function renderEvents(events) {
  const signature = events.map((event) => event.event_id).join("|");
  if (signature === renderedEventSignature) return;
  renderedEventSignature = signature;
  elements.eventCount.textContent = String(events.length);
  if (!events.length) {
    const item = document.createElement("li");
    item.textContent = "Events appear here as the backend advances.";
    elements.eventList.replaceChildren(item);
    return;
  }
  const fragment = document.createDocumentFragment();
  [...events].reverse().forEach((event) => {
    const item = document.createElement("li");
    const time = document.createElement("span");
    time.className = "event-time";
    time.textContent = `${Number(event.simulation_time).toFixed(1)}s · `;
    item.append(time);
    const message = event.entity_id ? `${event.entity_id}: ${event.message}` : event.message;
    item.append(document.createTextNode(message));
    if (event.entity_id) {
      item.tabIndex = 0;
      item.setAttribute("role", "button");
      item.addEventListener("click", () => selectEntity(event.entity_id));
      item.addEventListener("keydown", (keyEvent) => {
        if (keyEvent.key === "Enter" || keyEvent.key === " ") {
          keyEvent.preventDefault();
          selectEntity(event.entity_id);
        }
      });
    }
    fragment.append(item);
  });
  elements.eventList.replaceChildren(fragment);
}

function renderResources(state) {
  const resources = state.resources || {};
  renderGateIndicators(resources.gates || []);
  const board = state.flight_board || {};
  const boardG1 = document.querySelector("#board-g1");
  const boardG2 = document.querySelector("#board-g2");
  if (boardG1) boardG1.textContent = `G1  ${board.G1 || "10:30"}`;
  if (boardG2) boardG2.textContent = `G2  ${board.G2 || "10:45"}`;
}

function renderGateIndicators(gates) {
  const layer = document.querySelector("#resource-indicators");
  if (!layer) return;
  const byId = new Map(gates.map((gate) => [gate.id, gate]));
  const width = Number(airportLayout.image.mapWidth);
  const height = width * Number(airportLayout.image.height) / Number(airportLayout.image.width);
  const lights = [];
  for (const [gateId, positions] of Object.entries(airportLayout.gateIndicators)) {
    const gate = byId.get(gateId);
    positions.forEach(([x, y], index) => {
      const state = !gate || index >= gate.capacity
        ? "inactive"
        : index < gate.available ? "available" : "occupied";
      const circle = svgElement("circle", {
        class: `resource-light ${state}`,
        cx: (x * width).toFixed(2),
        cy: (y * height).toFixed(2),
        r: 5,
        "aria-label": `${gateId} permit ${index + 1}: ${state}`,
      });
      const title = svgElement("title");
      title.textContent = `${gateId} permit ${index + 1}: ${state}`;
      circle.append(title);
      lights.push(circle);
    });
  }
  layer.replaceChildren(...lights);
}

function renderStageStrip(state) {
  document.querySelectorAll(".stage-step").forEach((step) => {
    const index = Number(step.dataset.stageIndex);
    step.classList.toggle("active", index === state.active_stage_index);
    step.classList.toggle("completed", (state.completed_stages || []).includes(
      ["ARRIVAL_CHECKIN", "SECURITY", "BOARDING", "BAGGAGE", "FLIGHT_BOARD", "RUNWAY"][index],
    ));
  });
  document.querySelectorAll("[data-map-stage]").forEach((node) => {
    node.classList.toggle("map-active", node.dataset.mapStage === state.active_stage);
  });
}

function renderOSVisualization(state) {
  const baggageActive = state.active_stage === "BAGGAGE";
  const raceActive = state.active_stage === "FLIGHT_BOARD";
  elements.baggageView.hidden = !baggageActive;
  elements.raceView.hidden = !raceActive;

  if (baggageActive) {
    const buffer = state.resources?.baggage_buffer || {
      capacity: 6,
      occupancy: 0,
      items: [],
      empty_slots: 6,
      available_items: 0,
      mutex_owner: null,
    };
    const demo = state.baggage_demo || {};
    elements.bagBufferCount.textContent = `${buffer.occupancy} / ${buffer.capacity}`;
    elements.bagProducerState.textContent = demo.producer_state || "READY";
    elements.bagConsumerState.textContent = demo.consumer_state || "READY";
    elements.bagMutexState.textContent = buffer.mutex_owner
      ? `LOCKED · ${buffer.mutex_owner}`
      : demo.mutex_owner
        ? `LOCKED · ${demo.mutex_owner}`
        : "UNLOCKED";
    elements.bagEmptySlots.textContent = String(buffer.empty_slots);
    elements.bagAvailableItems.textContent = String(buffer.available_items);

    const bagBySlot = new Map(
      (state.bags || [])
        .filter((bag) => bag.status === "IN_BUFFER" && Number.isInteger(bag.buffer_position))
        .map((bag) => [bag.buffer_position, bag]),
    );
    const slotNodes = [];
    for (let index = 0; index < buffer.capacity; index += 1) {
      const slot = document.createElement("div");
      const bag = bagBySlot.get(index);
      slot.className = `buffer-slot ${bag ? "occupied" : "empty"}`;
      const label = document.createElement("span");
      label.textContent = `S${index + 1}`;
      const value = document.createElement("strong");
      value.textContent = bag ? bag.id : "EMPTY";
      slot.append(label, value);
      slotNodes.push(slot);
    }
    elements.bagBufferSlots.replaceChildren(...slotNodes);
  }

  if (raceActive) {
    const race = state.race_demo || {};
    const board = state.flight_board || {};
    const owner = state.resources?.flight_board_mutex_owner || race.mutex_owner;
    elements.racePhase.textContent = race.phase || "RACE";
    elements.boardG1Value.textContent = board.G1 || "10:30";
    elements.raceMutexState.textContent = owner ? `LOCKED · ${owner}` : "UNLOCKED";
    const processNodes = [];
    for (const [processId, process] of Object.entries(race.processes || {})) {
      const row = document.createElement("div");
      const name = document.createElement("strong");
      name.textContent = processId;
      const detail = document.createElement("span");
      detail.textContent = `${process.state || "READY"} · ${process.operation || "Waiting"}`;
      row.append(name, detail);
      processNodes.push(row);
    }
    if (!processNodes.length) {
      const row = document.createElement("div");
      row.textContent = "Processes start when the stage begins.";
      processNodes.push(row);
    }
    elements.raceProcesses.replaceChildren(...processNodes);
    elements.raceActual.textContent = race.actual_result || "10:50";
    elements.raceMutexResult.textContent =
      race.phase === "MUTEX" && race.updated_value ? race.updated_value : "11:20";
  }
}

function appendDefinitionList(container, entries) {
  container.replaceChildren();
  for (const [label, value] of entries) {
    const row = document.createElement("div");
    const term = document.createElement("dt");
    term.textContent = label;
    const description = document.createElement("dd");
    description.textContent = String(value);
    row.append(term, description);
    container.append(row);
  }
}

function appendPopupEvents(container, events) {
  container.replaceChildren();
  if (!events.length) {
    const item = document.createElement("li");
    item.textContent = "Waiting for the simulation engine to emit an event.";
    container.append(item);
    return;
  }
  const fragment = document.createDocumentFragment();
  [...events].reverse().slice(0, 30).forEach((event) => {
    const item = document.createElement("li");
    const time = document.createElement("time");
    time.textContent = `${Number(event.simulation_time).toFixed(1)}s`;
    const message = document.createElement("span");
    message.textContent = event.entity_id ? `${event.entity_id}: ${event.message}` : event.message;
    item.append(time, message);
    fragment.append(item);
  });
  container.replaceChildren(fragment);
}

function renderBaggagePopup(state) {
  if (!state.trial_id) return;
  const buffer = state.resources?.baggage_buffer || {
    capacity: 6,
    occupancy: 0,
    items: [],
    empty_slots: 6,
    available_items: 0,
    mutex_owner: null,
  };
  const demo = state.baggage_demo || {};
  const summary = state.baggage_summary || {
    produced: 0,
    inserted: 0,
    consumed: 0,
    completed: 0,
    waiting: 0,
    inside_buffer: 0,
    associated_with_passengers: 0,
    passengers: [],
  };
  const producerState = demo.producer_state || "READY";
  const consumerState = demo.consumer_state || "READY";
  elements.popupProducerState.textContent = producerState;
  elements.popupConsumerState.textContent = consumerState;
  elements.popupProducerNode.classList.toggle("active", producerState === "RUNNING");
  elements.popupProducerNode.classList.toggle("waiting", ["WAITING", "BLOCKED"].includes(producerState));
  elements.popupConsumerNode.classList.toggle("active", consumerState === "RUNNING");
  elements.popupConsumerNode.classList.toggle("waiting", ["WAITING", "BLOCKED"].includes(consumerState));

  const slotNodes = [];
  const itemSlots = new Map(
    (state.bags || [])
      .filter((bag) => bag.status === "IN_BUFFER" && Number.isInteger(bag.buffer_position))
      .map((bag) => [bag.buffer_position, bag]),
  );
  for (let index = 0; index < buffer.capacity; index += 1) {
    const slot = document.createElement("div");
    const bag = itemSlots.get(index);
    slot.className = `popup-buffer-slot ${bag ? "occupied" : "empty"}`;
    slot.innerHTML = `<span>S${index + 1}</span><strong>${bag ? bag.id : "EMPTY"}</strong>`;
    slotNodes.push(slot);
  }
  elements.popupBufferSlots.replaceChildren(...slotNodes);

  const bagNodes = [];
  for (const [bagIndex, bag] of (state.bags || []).entries()) {
    if (bag.status === "LOADED") continue;
    const node = document.createElement("div");
    node.className = "popup-bag";
    node.title = `${bag.id} · ${bag.owner_passenger_id} · ${bag.lifecycle || bag.status}`;
    node.dataset.status = bag.status;
    node.textContent = bag.id;
    if (bag.status === "IN_BUFFER" && Number.isInteger(bag.buffer_position)) {
      node.style.setProperty("--bag-slot", String(bag.buffer_position));
      node.classList.add("in-buffer");
    } else if (bag.status === "LOADING") {
      node.classList.add("moving-to-consumer");
    } else if (bag.lifecycle === "WAITING_FOR_BUFFER") {
      node.classList.add("waiting-for-buffer");
    } else {
      node.classList.add("at-producer");
      const column = bagIndex % 5;
      const row = Math.floor(bagIndex / 5);
      node.style.left = `calc(7% + ${column * 11}%)`;
      node.style.top = `${18 + row * 34}px`;
    }
    bagNodes.push(node);
  }
  elements.popupBaggageEntities.replaceChildren(...bagNodes);
  elements.popupDestinationCount.textContent =
    `${summary.completed} of ${summary.associated_with_passengers} associated passenger bags completed`;

  appendDefinitionList(elements.popupBaggageSync, [
    ["Capacity", buffer.capacity],
    ["Occupied", buffer.occupancy],
    ["Empty slots", buffer.empty_slots],
    ["Available items", buffer.available_items],
    ["Mutex", buffer.mutex_owner ? `LOCKED · ${buffer.mutex_owner}` : "UNLOCKED"],
    ["Producer", producerState],
    ["Consumer", consumerState],
  ]);
  appendDefinitionList(elements.popupBaggageSummary, [
    ["Produced", summary.produced],
    ["Inserted", summary.inserted],
    ["Consumed", summary.consumed],
    ["Completed", summary.completed],
    ["Waiting", summary.waiting],
    ["In buffer", summary.inside_buffer],
    ["Passenger-associated", summary.associated_with_passengers],
  ]);
  const baggageEvents = (state.event_log || []).filter((event) =>
    [
      "BAG_CREATED",
      "PRODUCER_REQUEST",
      "PRODUCER_BLOCKED",
      "BAG_PRODUCED",
      "CONSUMER_BLOCKED",
      "BAG_CONSUMED",
      "BAG_REACHED_DESTINATION",
      "BAG_LOADED",
    ].includes(event.event_type),
  );
  appendPopupEvents(elements.popupBaggageEvents, baggageEvents);
}

function renderRacePopup(state) {
  if (!state.trial_id) return;
  const race = state.race_demo || {};
  const board = state.flight_board || {};
  const owner = state.resources?.flight_board_mutex_owner || race.mutex_owner;
  elements.popupG1Value.textContent = board.G1 || "10:30";
  elements.popupG2Value.textContent = board.G2 || "10:45";
  elements.popupG3Value.textContent = board.G3 || "11:00";
  elements.popupLockVisual.textContent = owner ? `MUTEX LOCKED · ${owner}` : "MUTEX UNLOCKED";
  elements.popupLockVisual.classList.toggle("locked", Boolean(owner));

  for (const [suffix, processId] of [["A", "Staff A"], ["B", "Staff B"]]) {
    const lane = suffix === "A" ? elements.popupProcessA : elements.popupProcessB;
    const process = (race.processes || {})[processId] || {};
    lane.querySelector("small").textContent =
      `${process.state || "READY"} · ${process.operation || "Waiting"}`;
    lane.classList.toggle("active", process.state === "RUNNING");
    lane.classList.toggle("waiting", process.state === "WAITING" || process.state === "BLOCKED");
    lane.classList.toggle("locked", owner === processId);
  }

  appendDefinitionList(elements.popupRaceSync, [
    ["Phase", race.phase || "RACE"],
    ["Mutex owner", owner || "None"],
    ["Waiting", (race.waiting_processes || []).join(", ") || "None"],
    ["Lost update", race.lost_update ? "REPRODUCED" : "NOT YET"],
    ["Actual result", race.actual_result || "10:50"],
    ["Mutex result", race.expected_result || "11:20"],
  ]);
  elements.popupRaceActual.textContent = race.actual_result || "10:50";
  elements.popupMutexActual.textContent =
    race.phase === "MUTEX" ? (race.updated_value || "11:20") : "11:20";
  const raceEvents = (state.event_log || []).filter((event) =>
    ["BOARD_READ", "BOARD_WRITE", "RACE_LOST_UPDATE", "LOCK_ACQUIRED", "LOCK_RELEASED"]
      .includes(event.event_type),
  );
  appendPopupEvents(elements.popupRaceEvents, raceEvents);
}

function renderControls(state) {
  const active = Boolean(state.trial_id);
  const running = state.trial_status === "RUNNING";
  const paused = state.trial_status === "PAUSED";
  const checkpoint = state.trial_status === "CHECKPOINT";
  elements.start.disabled = active && !state.final_complete;
  elements.capacity.disabled = active && !state.final_complete;
  elements.algorithm.disabled = active && !state.final_complete;
  elements.randomEvents.disabled = active && !state.final_complete;
  elements.pause.disabled = !(running || paused);
  elements.step.disabled = !paused;
  elements.pause.textContent = paused ? "Resume" : "Pause";
  elements.pause.classList.toggle("button-primary", paused);
  elements.pause.classList.toggle("button-secondary", !paused);
  elements.continue.hidden = !state.can_continue;
  elements.restart.disabled = !active;
  elements.speed.disabled = !running && !paused;
  elements.spawn.disabled = !running && !paused;
  elements.spawnType.disabled = !running && !paused;
  for (const id of ["baggage-popup-pause", "race-popup-pause"]) {
    const button = document.querySelector(`#${id}`);
    button.textContent = paused ? "Resume" : "Pause";
    button.disabled = !(running || paused);
  }
  elements.mainMenu.disabled = false;
  if (state.final_complete) {
    elements.start.disabled = false;
    elements.start.textContent = "New Simulation";
  } else {
    elements.start.textContent = "Start Simulation";
  }
  if (checkpoint && state.active_stage_index === 5) {
    elements.continue.hidden = true;
  }
}

function renderState(state) {
  currentState = state;
  const status = state.trial_status || "SETUP";
  elements.status.textContent = status.replaceAll("_", " ");
  elements.status.className = `status-pill status-${status.toLowerCase()}`;
  elements.stepNumber.textContent = String((state.active_stage_index || 0) + 1).padStart(2, "0");
  elements.stageName.textContent = state.stage?.name || "Entrance + Check-in";
  elements.algorithmName.textContent = state.stage?.concept || "FCFS / Round Robin";
  elements.spawned.textContent = String(state.spawned_count || 0);
  elements.total.textContent = String(state.total_passengers || 0);
  const progress = Number(state.stage_progress || 0);
  elements.progressValue.textContent = `${Math.round(progress)}%`;
  elements.progressFill.style.width = `${Math.max(0, Math.min(100, progress))}%`;
  elements.progressBar.setAttribute("aria-valuenow", String(Math.round(progress)));
  renderPassengers(state.passengers || [], state.selected_entity_id);
  renderEntities(
    state.entities || [],
    state.selected_entity_id,
    state.trial_status,
    state.speed || 1,
  );
  renderEvents(state.event_log || []);
  renderResources(state);
  renderOSVisualization(state);
  renderBaggagePopup(state);
  renderRacePopup(state);
  renderStageStrip(state);
  renderControls(state);
}

async function refreshState() {
  try {
    const response = await requestJson("/api/state");
    renderState(response.state);
  } catch (error) {
    showToast(error.message);
  } finally {
    pollTimer = window.setTimeout(refreshState, 300);
  }
}

async function startSimulation() {
  const capacity = Number(elements.capacity.value);
  if (!Number.isInteger(capacity) || capacity < 1 || capacity > 20) {
    showToast("Passenger capacity must be a whole number from 1 to 20.");
    elements.capacity.focus();
    return;
  }
  try {
    const response = await post("/api/start", {
      capacity,
      algorithm: elements.algorithm.value,
      seed: 203,
      random_events: elements.randomEvents.checked,
      counter_count: 1,
      gate_capacity: 1,
    });
    renderState(response.state);
    showToast("Trial started. Passenger records are loading from the Python engine.", true);
  } catch (error) {
    showToast(error.message);
  }
}

async function selectEntity(entityId) {
  if (!currentState?.trial_id) return;
  try {
    const response = await post("/api/select", { entity_id: entityId });
    renderState(response.state);
  } catch (error) {
    showToast(error.message);
  }
}

elements.start.addEventListener("click", startSimulation);
elements.pause.addEventListener("click", async () => {
  try {
    const response = await post(currentState?.trial_status === "PAUSED" ? "/api/resume" : "/api/pause");
    renderState(response.state);
  } catch (error) {
    showToast(error.message);
  }
});
elements.step.addEventListener("click", async () => {
  try {
    const response = await post("/api/step");
    renderState(response.state);
  } catch (error) {
    showToast(error.message);
  }
});
elements.continue.addEventListener("click", async () => {
  try {
    const response = await post("/api/continue");
    renderState(response.state);
  } catch (error) {
    showToast(error.message);
  }
});
elements.restart.addEventListener("click", async () => {
  if (!window.confirm("Restart this trial? Passenger and event history will be cleared.")) return;
  try {
    const response = await post("/api/restart");
    rowNodes.clear();
    renderedPassengerSignature = null;
    entityNodes.clear();
    elements.entities.replaceChildren();
    renderState(response.state);
    showToast("Trial reset. You can configure a new simulation.", true);
  } catch (error) {
    showToast(error.message);
  }
});
elements.mainMenu.addEventListener("click", async () => {
  if (currentState?.trial_id && !currentState.final_complete &&
      !window.confirm("Return to setup and clear the current trial?")) return;
  try {
    const response = await post("/api/restart");
    rowNodes.clear();
    renderedPassengerSignature = null;
    entityNodes.clear();
    elements.entities.replaceChildren();
    renderState(response.state);
  } catch (error) {
    showToast(error.message);
  }
});
elements.speed.addEventListener("change", async () => {
  try {
    const response = await post("/api/speed", { speed: Number(elements.speed.value) });
    renderState(response.state);
  } catch (error) {
    showToast(error.message);
  }
});
elements.spawn.addEventListener("click", async () => {
  try {
    const response = await post("/api/spawn", { aircraft_type: elements.spawnType.value });
    renderState(response.state);
    showToast("Aircraft joined the runway scheduler.", true);
  } catch (error) {
    showToast(error.message);
  }
});
elements.compare.addEventListener("click", async () => {
  const capacity = Number(elements.capacity.value);
  if (!Number.isInteger(capacity) || capacity < 1 || capacity > 20) {
    showToast("Enter a passenger capacity from 1 to 20 before comparing.");
    return;
  }
  try {
    const query = new URLSearchParams({ capacity: String(capacity), seed: "203" });
    const response = await requestJson(`/api/compare?${query}`);
    elements.comparisonRows.replaceChildren();
    response.comparison.results.forEach((result) => {
      const row = document.createElement("tr");
      [
        result.algorithm,
        `${result.waiting_time.toFixed(2)} s`,
        `${result.turnaround_time.toFixed(2)} s`,
        `${result.response_time.toFixed(2)} s`,
        `${result.throughput.toFixed(3)}/s`,
      ].forEach((value) => {
        const cell = document.createElement("td");
        cell.textContent = value;
        row.append(cell);
      });
      elements.comparisonRows.append(row);
    });
    elements.compareDialog.showModal();
  } catch (error) {
    showToast(error.message);
  }
});

document.querySelector("#capacity").addEventListener("keydown", (event) => {
  if (event.key === "Enter") startSimulation();
});

function openSimulationPopup(dialog) {
  if (!currentState?.trial_id) {
    showToast("Start a simulation before opening an operating-system lab.");
    return;
  }
  if (!dialog.open) dialog.showModal();
  renderState(currentState);
}

document.querySelectorAll(".stage-popup-trigger").forEach((trigger) => {
  const openPopup = () => {
    const dialog = document.querySelector(`#${trigger.dataset.popup}`);
    openSimulationPopup(dialog);
  };
  trigger.addEventListener("click", openPopup);
  trigger.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openPopup();
    }
  });
});

document.querySelectorAll("[data-map-stage='BAGGAGE'], [data-map-stage='FLIGHT_BOARD']").forEach((node) => {
  node.classList.add("stage-popup-trigger");
  node.setAttribute("role", "button");
  node.setAttribute("tabindex", "0");
  const openPopup = () => openSimulationPopup(
    node.dataset.mapStage === "BAGGAGE" ? elements.baggageDialog : elements.raceDialog,
  );
  node.addEventListener("click", openPopup);
  node.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openPopup();
    }
  });
});

for (const dialog of [elements.baggageDialog, elements.raceDialog]) {
  const closeButton = dialog.querySelector(".dialog-close");
  closeButton.addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
  const minimizeButton = dialog.querySelector(".dialog-icon-button[id$='-minimize']");
  if (minimizeButton) {
    minimizeButton.addEventListener("click", () => {
      dialog.classList.toggle("minimized");
      minimizeButton.textContent = dialog.classList.contains("minimized") ? "□" : "−";
    });
  }
}

async function togglePopupPause(button) {
  try {
    const response = await post(
      currentState?.trial_status === "PAUSED" ? "/api/resume" : "/api/pause",
    );
    renderState(response.state);
  } catch (error) {
    showToast(error.message);
  }
}

document.querySelector("#baggage-popup-pause").addEventListener("click", togglePopupPause);
document.querySelector("#race-popup-pause").addEventListener("click", togglePopupPause);

for (const buttonId of ["baggage-popup-step", "race-popup-step"]) {
  document.querySelector(`#${buttonId}`).addEventListener("click", async () => {
    if (currentState?.trial_status !== "PAUSED") {
      showToast("Pause the simulation before stepping forward.");
      return;
    }
    try {
      const response = await post("/api/step");
      renderState(response.state);
    } catch (error) {
      showToast(error.message);
    }
  });
}

refreshState();
