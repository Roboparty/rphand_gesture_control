from __future__ import annotations

from copy import deepcopy
from io import BytesIO, TextIOWrapper

import numpy as np

import main as app


def test_packaged_diagnostic_stream_is_reconfigured_to_utf8():
    raw_output = BytesIO()
    packaged_stream = TextIOWrapper(raw_output, encoding="cp1252")

    app.configure_text_stream_utf8(packaged_stream)
    packaged_stream.write("仿真灵巧手已连接")
    packaged_stream.flush()

    assert raw_output.getvalue().decode("utf-8") == "仿真灵巧手已连接"


class Observation:
    detected = True
    curls = {"thumb": 0.5, "index": 0.5}
    finger_retractions = {"middle": 0.0, "ring": 0.0, "pinky": 0.0}
    thumb_spread = 0.0
    pinch_strength = 0.0
    gesture = "unknown"
    world_landmarks = np.zeros((21, 3), dtype=np.float64)


class Recognizer:
    def __init__(self):
        self.process_calls = 0

    def process(self, _frame):
        self.process_calls += 1
        return Observation()

    def draw_landmarks(self, _frame, _observation):
        return None

    def close(self):
        return None


class Mapper:
    def __init__(self, joint_names=None):
        self.joint_names = list(joint_names or ["joint_1"])
        self.num_joints = len(self.joint_names)

    def calibrate_inputs(self, values):
        return dict(values)

    def map_mirror(
        self,
        _values,
        pinch_strength=0.0,
        finger_retractions=None,
    ):
        return [5000.0] * self.num_joints

    def map_preset(self, _gesture):
        return None


class ExperimentalMapper:
    def __init__(self, joints, *_args, **_kwargs):
        self.num_joints = len(joints)
        self.reset_calls = []

    def reset(self, current_positions=None):
        self.reset_calls.append(
            None if current_positions is None else list(current_positions)
        )

    def map_observation(self, _observation):
        return [7000.0] * self.num_joints, {
            "thumb": 0.7,
            "thumb_spread": 0.7,
            "index": 0.7,
            "middle": 0.7,
            "ring": 0.7,
            "pinky": 0.7,
        }


class Camera:
    def set(self, _prop, _value):
        return None

    def isOpened(self):
        return True

    def read(self):
        return True, np.zeros((16, 24, 3), dtype=np.uint8)

    def release(self):
        return None


class Driver:
    def motion_fault(self, *, after_home=False):
        return ""

    def __init__(self):
        self.stop_calls = 0
        self.recover_calls = 0
        self.home_calls = 0
        self.stopped = False
        self.connected = False
        self.commands = []

    def connect(self):
        self.connected = True
        return True

    def disconnect(self):
        self.connected = False

    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        self.stop_calls += 1

    def recover(self):
        self.recover_calls += 1
        if not self.connected:
            return False
        self.stopped = False
        return True

    def home_motors(self):
        self.home_calls += 1
        return self.connected and not self.stopped

    def set_joint_positions(self, positions, speed=None):
        self.commands.append(list(positions))
        return True

    def get_state(self):
        return {"joint_1": 5000.0}

    @property
    def is_connected(self):
        return self.connected


class FakeBridge:
    def __init__(self, keys=None):
        self.keys = iter(keys or [ord("e"), ord("q")])
        self.frames = 0
        self.states = []
        self.events = []
        self.closed = False

    def publish_status(self, phase, *, state="starting", **details):
        self.events.append(
            {"type": "status", "phase": phase, "state": state, **details}
        )

    def publish_ready(self):
        self.events.append({"type": "ready"})

    def publish_fatal(self, code, message, *, retryable=True):
        self.events.append(
            {
                "type": "fatal",
                "code": code,
                "message": message,
                "retryable": retryable,
            }
        )

    def submit_frame(self, _frame, *, now=None, state=None):
        self.frames += 1
        self.states.append(None if state is None else dict(state))
        return True

    def poll_key(self):
        return next(self.keys)

    def close(self):
        self.closed = True


def test_electron_bridge_reuses_the_existing_emergency_stop_branch(monkeypatch):
    config = deepcopy(app.load_config("config.yaml"))
    config["camera"]["mirror"] = False
    config["control"]["mode"] = "mirror"
    config["control"]["send_rate_hz"] = 1000
    config["hand"]["joints"] = [
        {"name": "joint_1", "src": "index", "range": [0, 10000]}
    ]
    driver = Driver()
    bridge = FakeBridge()

    monkeypatch.setattr(app, "load_config", lambda _path: config)
    monkeypatch.setattr(app, "GestureRecognizer", lambda **_kwargs: Recognizer())
    monkeypatch.setattr(app, "GestureMapper", lambda *_args, **_kwargs: Mapper())
    monkeypatch.setattr(app, "DexPilot6DofMapper", ExperimentalMapper)
    monkeypatch.setattr(app, "make_driver", lambda _cfg, _names: driver)
    monkeypatch.setattr(app.cv2, "VideoCapture", lambda *_args: Camera())
    monkeypatch.setattr(
        app.cv2,
        "imshow",
        lambda *_args: (_ for _ in ()).throw(AssertionError("imshow called")),
    )
    monkeypatch.setattr(
        app.cv2,
        "waitKey",
        lambda *_args: (_ for _ in ()).throw(AssertionError("waitKey called")),
    )
    monkeypatch.setattr(app.cv2, "destroyAllWindows", lambda: None)
    monkeypatch.setattr(
        app,
        "draw_hud",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Electron mode must not composite the OpenCV HUD")
        ),
    )
    monkeypatch.setattr(app, "ElectronBridge", lambda *_args, **_kwargs: bridge, raising=False)
    monkeypatch.setattr(app.os, "system", lambda _command: 0)

    result = app.main(["--driver", "sim", "--electron-bridge"])

    assert result == 0
    assert bridge.frames == 2
    assert bridge.closed is True
    assert driver.stop_calls == 1
    assert {"type": "ready"} in bridge.events
    assert bridge.states[0]["telemetry"]["gesture"] == "unknown"
    assert bridge.states[0]["telemetry"]["joints"][0]["value"] == 5000.0


def _run_bridge_session(
    monkeypatch,
    keys,
    *,
    monotonic_times=None,
    safe_return_duration_s=1.2,
    lost_action="open",
    joints=None,
):
    config = deepcopy(app.load_config("config.yaml"))
    config["camera"]["mirror"] = False
    config["control"]["mode"] = "mirror"
    config["control"]["send_rate_hz"] = 1000
    config["hand"]["joints"] = joints or [
        {"name": "joint_1", "src": "index", "range": [0, 10000]}
    ]
    config["safety"] = {
        "tracking": {
            "grace_period_s": 0.0,
            "lost_action": lost_action,
            "safe_return_duration_s": safe_return_duration_s,
        }
    }
    driver = Driver()
    bridge = FakeBridge(keys)
    recognizer = Recognizer()
    mapper = Mapper([joint["name"] for joint in config["hand"]["joints"]])

    monkeypatch.setattr(app, "load_config", lambda _path: config)
    monkeypatch.setattr(app, "GestureRecognizer", lambda **_kwargs: recognizer)
    monkeypatch.setattr(app, "GestureMapper", lambda *_args, **_kwargs: mapper)
    monkeypatch.setattr(app, "DexPilot6DofMapper", ExperimentalMapper)
    monkeypatch.setattr(app, "make_driver", lambda _cfg, _names: driver)
    monkeypatch.setattr(app.cv2, "VideoCapture", lambda *_args: Camera())
    monkeypatch.setattr(app.cv2, "destroyAllWindows", lambda: None)
    monkeypatch.setattr(
        app,
        "draw_hud",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Electron mode must not composite the OpenCV HUD")
        ),
    )
    monkeypatch.setattr(app, "ElectronBridge", lambda *_args, **_kwargs: bridge, raising=False)
    monkeypatch.setattr(app.os, "system", lambda _command: 0)
    if monotonic_times is not None:
        times = iter(monotonic_times)
        monkeypatch.setattr(app.time, "monotonic", lambda: next(times))

    result = app.main(["--driver", "sim", "--electron-bridge"])
    return result, bridge, recognizer, driver


def test_old_mode_hotkey_leaves_tracking_active(monkeypatch):
    result, bridge, _recognizer, _driver = _run_bridge_session(
        monkeypatch,
        [ord("m"), ord("q")],
    )

    assert result == 0
    assert [state["mode"] for state in bridge.states] == ["mirror", "mirror"]


def test_retargeting_can_switch_to_dexpilot_and_back_without_stopping_driver(
    monkeypatch,
):
    joints = [
        {"name": name, "src": source, "range": [0, 10000]}
        for name, source in (
            ("thumb_bend", "thumb"),
            ("thumb_rotate", "thumb_spread"),
            ("index_finger", "index"),
            ("middle_finger", "middle"),
            ("ring_finger", "ring"),
            ("pinky_finger", "pinky"),
        )
    ]

    result, bridge, _recognizer, driver = _run_bridge_session(
        monkeypatch,
        [
            app.KEY_RETARGETING_DEXPILOT,
            0,
            app.KEY_RETARGETING_STABLE,
            ord("q"),
        ],
        joints=joints,
    )

    assert result == 0
    assert [state["retargeting_strategy"] for state in bridge.states] == [
        "stable",
        "dexpilot",
        "dexpilot",
        "stable",
    ]
    assert [state["retargeting_effective"] for state in bridge.states] == [
        "stable",
        "dexpilot",
        "dexpilot",
        "stable",
    ]
    assert driver.stop_calls == 0
    assert all(
        len(command) == 6 and all(np.isfinite(value) for value in command)
        for command in driver.commands
    )


def test_disabling_detection_keeps_frames_but_skips_recognition(monkeypatch):
    result, bridge, recognizer, _driver = _run_bridge_session(
        monkeypatch,
        [app.KEY_TOGGLE_DETECTION, 0, ord("q")],
    )

    assert result == 0
    assert bridge.frames == 3
    assert recognizer.process_calls == 1
    assert [state["detection_enabled"] for state in bridge.states] == [
        True,
        False,
        False,
    ]


def test_disabling_detection_returns_to_safe_open_even_while_paused(monkeypatch):
    result, _bridge, _recognizer, driver = _run_bridge_session(
        monkeypatch,
        [ord(" "), app.KEY_TOGGLE_DETECTION, 0, ord("q")],
        monotonic_times=[0.0, 1.0, 2.0, 3.0],
        safe_return_duration_s=0.0,
    )

    assert result == 0
    assert driver.commands[0] == [5000.0]
    assert driver.commands[-1] == [0.0]


def test_electron_recovery_disables_tracking_and_returns_to_safe_open(monkeypatch):
    result, bridge, recognizer, driver = _run_bridge_session(
        monkeypatch,
        [ord("e"), 0, 0x1005, 0, ord("q")],
        monotonic_times=[0.0, 1.0, 2.0, 3.0, 4.0],
        safe_return_duration_s=0.0,
    )

    assert result == 0
    assert driver.recover_calls == 1
    assert driver.commands[0] == [5000.0]
    assert driver.commands[-1] == [0.0]
    assert recognizer.process_calls == 3
    assert [state.get("safety_state") for state in bridge.states] == [
        "tracking",
        "stopped",
        "stopped",
        "safe_hold",
        "safe_hold",
    ]
    assert bridge.states[-1]["detection_enabled"] is False
    assert bridge.states[-1]["sending"] is False


def reset_session(monkeypatch, keys):
    from itertools import count
    return _run_bridge_session(monkeypatch, keys, monotonic_times=count(0, 10), lost_action="stop")


def test_reset_runs_two_homes_and_resumes(monkeypatch):
    result, bridge, _, driver = reset_session(monkeypatch, [app.KEY_HOME_MOTORS, app.KEY_HOME_MOTORS, 0, 0, ord("q")])
    assert result == 0 and driver.home_calls == 2 and driver.stop_calls == 0
    assert [s["sending"] for s in bridge.states] == [True, False, False, False, True]
    assert driver.commands == [[5000.0], [5000.0]]
    assert bridge.states[-1]["detection_enabled"]


def test_emergency_cancels_second_home(monkeypatch):
    result, bridge, _, driver = reset_session(monkeypatch, [app.KEY_HOME_MOTORS, 0, ord("e"), 0, ord("q")])
    assert result == 0 and driver.home_calls == 1 and driver.stop_calls == 1
    assert bridge.states[-1]["safety_state"] == "stopped"


def test_reset_reconnects_before_restarting_process(monkeypatch):
    attempts = []
    def connect(driver, *, transport_only=False):
        attempts.append(transport_only)
        driver.connected = True
        return True
    monkeypatch.setattr(Driver, "connect", connect)
    results = iter([False, True])
    monkeypatch.setattr(Driver, "recover", lambda self: next(results))
    result, bridge, _, driver = reset_session(monkeypatch, [app.KEY_HOME_MOTORS, 0, 0, 0, 0, 0, ord("q")])
    assert attempts == [False, True] and result == 0 and driver.home_calls == 2
    assert bridge.states[-1]["sending"]


def test_reset_requests_replacement_after_reconnect_failure(monkeypatch):
    monkeypatch.setattr(Driver, "recover", lambda self: False)
    monkeypatch.setattr(Driver, "connect", lambda self, *, transport_only=False: not transport_only)
    result, _, _, driver = reset_session(monkeypatch, [app.KEY_HOME_MOTORS, 0])
    assert result == 42 and driver.home_calls == 0


def test_transport_failure_during_final_home_wait_never_resumes_tracking(monkeypatch):
    def home(driver):
        driver.home_calls += 1
        if driver.home_calls == 2:
            driver.connected = False  # delayed CANFD callback, SDK returned success
        return True

    monkeypatch.setattr(Driver, "home_motors", home)
    def connect(driver, *, transport_only=False):
        driver.connected = not transport_only
        return driver.connected

    monkeypatch.setattr(Driver, "connect", connect)
    result, bridge, _, driver = reset_session(monkeypatch, [app.KEY_HOME_MOTORS, 0, 0, 0, 0])
    assert result == 42 and driver.home_calls == 2
    assert all(not state["sending"] and not state["detection_enabled"] for state in bridge.states[1:])
    assert driver.commands == [[5000.0]]


def test_explicit_restart_can_start_from_latched_stop(monkeypatch):
    result, bridge, _, driver = reset_session(monkeypatch, [ord("e"), app.KEY_HOME_MOTORS, 0, 0, 0, ord("q")])
    assert result == 0 and driver.home_calls == 2
    assert bridge.states[1]["safety_state"] == "stopped"
    assert bridge.states[-1]["sending"] and bridge.states[-1]["detection_enabled"]


def test_motor_still_homing_aborts_without_reconnect_or_another_home(monkeypatch):
    monkeypatch.setattr(Driver, "motion_fault", lambda self, *, after_home=False:
                        "电机 1 未停止" if after_home else "")
    result, bridge, _, driver = reset_session(monkeypatch, [app.KEY_HOME_MOTORS, 0, 0, 0, ord("q")])
    assert result == 0 and driver.home_calls == driver.stop_calls == 1
    assert bridge.states[-1]["safety_state"] == "stopped"
    assert not bridge.states[-1]["sending"] and "中止" in bridge.states[-1]["reset_message"]


def test_failed_recovery_visible_and_stop_stays_latched(monkeypatch):
    monkeypatch.setattr(Driver, "recover", lambda self: False)
    result, bridge, _, driver = reset_session(monkeypatch, [ord("e"), ord("r"), ord("q")])
    assert result == 0 and driver.home_calls == 0
    assert bridge.states[-1]["safety_state"] == "stopped"
    assert "恢复失败" in bridge.states[-1]["reset_message"]


def test_recover_broken_transport_reconnects_without_homing(monkeypatch):
    calls = []
    def connect(driver, *, transport_only=False):
        calls.append(transport_only)
        driver.connected = True
        return True
    original_stop = Driver.stop
    def stop(driver):
        original_stop(driver)
        driver.connected = False
    monkeypatch.setattr(Driver, "connect", connect)
    monkeypatch.setattr(Driver, "stop", stop)
    result, bridge, _, driver = reset_session(monkeypatch, [ord("e"), ord("r"), 0, ord("q")])
    assert result == 0 and calls == [False, True]
    assert driver.home_calls == 0 and driver.recover_calls == 1
    assert bridge.states[-1]["safety_state"] != "stopped"
    assert not bridge.states[-1]["sending"]


def test_stop_during_recovery_reconnect_never_enables_motors(monkeypatch):
    def connect(driver, *, transport_only=False):
        driver.connected = True
        return True
    def stop(driver):
        driver.stop_calls += 1
        driver.connected = False
    monkeypatch.setattr(Driver, "connect", connect)
    monkeypatch.setattr(Driver, "stop", stop)
    result, bridge, _, driver = reset_session(monkeypatch, [ord("e"), ord("r"), ord("e"), ord("q")])
    assert result == 0 and driver.recover_calls == driver.home_calls == 0
    assert bridge.states[-1]["safety_state"] == "stopped" and not bridge.states[-1]["sending"]
