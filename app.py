from flask import Flask, jsonify, render_template, request

from airport_layout import AIRPORT_LAYOUT
from simulation import SimulationEngine

app = Flask(__name__)
engine = SimulationEngine()


def json_body():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValueError("Send a JSON object with the requested settings.")
    return body


def success(payload):
    return jsonify({"ok": True, **payload})


def api_error(error, status=400):
    return jsonify({"ok": False, "error": str(error)}), status


@app.get("/")
def index():
    return render_template("index.html", airport_layout=AIRPORT_LAYOUT)


@app.get("/api/state")
def get_state():
    return success({"state": engine.poll()})


@app.post("/api/start")
def start():
    try:
        body = json_body()
        state = engine.start_trial(
            capacity=body.get("capacity"),
            algorithm=body.get("algorithm", "FCFS"),
            seed=body.get("seed"),
            random_events=body.get("random_events", False),
            counter_count=body.get("counter_count", 1),
            gate_capacity=body.get("gate_capacity", 1),
        )
        return success({"state": state})
    except ValueError as error:
        return api_error(error)


@app.post("/api/pause")
def pause():
    try:
        return success({"state": engine.pause()})
    except ValueError as error:
        return api_error(error)


@app.post("/api/resume")
def resume():
    try:
        return success({"state": engine.resume()})
    except ValueError as error:
        return api_error(error)


@app.post("/api/step")
def step_forward():
    try:
        return success({"state": engine.step_forward()})
    except ValueError as error:
        return api_error(error)


@app.post("/api/continue")
def continue_stage():
    try:
        return success({"state": engine.continue_stage()})
    except ValueError as error:
        return api_error(error)


@app.post("/api/restart")
def restart():
    return success({"state": engine.restart()})


@app.post("/api/speed")
def speed():
    try:
        body = json_body()
        return success({"state": engine.set_speed(body.get("speed"))})
    except ValueError as error:
        return api_error(error)


@app.post("/api/spawn")
def spawn():
    try:
        body = json_body()
        return success(
            {"state": engine.spawn_aircraft(body.get("aircraft_type", ""))}
        )
    except ValueError as error:
        return api_error(error)


@app.post("/api/select")
def select():
    try:
        body = json_body()
        return success({"state": engine.select_entity(body.get("entity_id", ""))})
    except ValueError as error:
        return api_error(error)


@app.get("/api/compare")
def compare():
    try:
        capacity = request.args.get("capacity", default=25, type=int)
        seed = request.args.get("seed", default=None, type=int)
        return success({"comparison": engine.compare_algorithms(capacity, seed)})
    except ValueError as error:
        return api_error(error)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
