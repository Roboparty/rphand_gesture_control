// Electron 渲染层控制器：把 Python 运行状态投影到 HUD，并把用户操作发回后端。
const frame = document.getElementById('frame');
const detectionToggle = document.getElementById('detection-toggle');
const sendingToggle = document.getElementById('sending-toggle');
const retargetingSelect = document.getElementById('retargeting-select');
const recoveryButton = document.getElementById('recover-control');
const homeButton = document.getElementById('home-motors');
const resetStatus = document.getElementById('reset-status');
const panelRetry = document.getElementById('retry-reset');
let resetPending = false;
let recoveryPending = false;
const stopButton = document.getElementById('emergency-stop');
const processState = document.getElementById('process-state');
const startupScreen = document.getElementById('startup-screen');
const startupLabel = document.getElementById('startup-label');
const startupProgressElement = document.getElementById('startup-progress');
const startupProgressBar = document.getElementById('startup-progress-bar');
const startupCenter = document.querySelector('.startup-center');
const startupError = document.getElementById('startup-error');
const startupErrorTitle = document.getElementById('startup-error-title');
const startupErrorMessage = document.getElementById('startup-error-message');
const startupErrorDetail = document.getElementById('startup-error-detail');
const retryButton = document.getElementById('retry-startup');
const exitButton = document.getElementById('exit-app');
const sendingState = document.getElementById('sending-state');
const gestureState = document.getElementById('gesture-state');
const gestureLabel = document.getElementById('gesture-label');
const jointTelemetry = document.getElementById('joint-telemetry');
const safetyBanner = document.getElementById('safety-banner');
const inputTracks = new Map(
  [...document.querySelectorAll('[data-input]')].map((row) => [
    row.dataset.input,
    row.querySelector('.telemetry-track'),
  ]),
);
let emergencyLatched = false;
let emergencyRequested = false;
let pendingDetection = null;
let pendingSending = null;
let pendingRetargeting = null;
let startupTick = 0;
let startupValue = 8;
let startupFinished = false;
let startupTimer = null;
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function renderStartupProgress(value) {
  startupValue = Math.min(Math.max(value, 0), 100);
  startupProgressBar.style.width = `${startupValue}%`;
  startupProgressElement.setAttribute('aria-valuenow', `${Math.round(startupValue)}`);
}

const startupProgress = {
  setAtLeast(value) {
    if (!startupFinished) renderStartupProgress(Math.max(startupValue, value));
  },
  setComplete() {
    if (startupFinished) return;
    startupFinished = true;
    stopStartupTimer();
    renderStartupProgress(100);
    startupScreen.dataset.state = 'ready';
    setTimeout(() => {
      startupScreen.hidden = true;
    }, reduceMotion ? 0 : 260);
  },
  fail(view) {
    startupFinished = false;
    stopStartupTimer();
    startupScreen.hidden = false;
    startupScreen.dataset.state = 'error';
    startupCenter.hidden = true;
    startupProgressElement.hidden = true;
    startupError.hidden = false;
    startupErrorTitle.textContent = view.title;
    startupErrorMessage.textContent = view.message;
    startupErrorDetail.textContent = view.detail;
    retryButton.disabled = !view.retryable;
    if (view.retryable) setTimeout(() => retryButton.focus(), 0);
  },
};

function stopStartupTimer() {
  if (startupTimer !== null) clearInterval(startupTimer);
  startupTimer = null;
}

function startStartupTimer() {
  stopStartupTimer();
  startupTimer = setInterval(() => {
    startupProgress.setAtLeast(window.rpHandStartup.nextSoftProgress(startupValue));
    if (!reduceMotion) {
      startupTick += 1;
      startupLabel.textContent = window.rpHandStartup.loadingLabel(startupTick);
    }
  }, 360);
}

function beginStartup() {
  startupFinished = false;
  startupTick = 0;
  startupValue = 8;
  startupScreen.hidden = false;
  startupScreen.dataset.state = 'loading';
  startupCenter.hidden = false;
  startupError.hidden = true;
  startupProgressElement.hidden = false;
  startupLabel.textContent = 'Loading';
  processState.hidden = true;
  retryButton.disabled = true;
  frame.removeAttribute('src');
  renderStartupProgress(8);
  setRuntimeControlsDisabled(true);
  startStartupTimer();
}

function completeStartupOnce() {
  startupProgress.setComplete();
}

function setProgress(track, width) {
  if (!track) return;
  track.firstElementChild.style.width = width;
  track.setAttribute('aria-valuenow', `${Number.parseInt(width, 10) || 0}`);
}

function setRuntimeControlsDisabled(disabled) {
  stopButton.disabled = disabled;
  recoveryButton.disabled = disabled;
  homeButton.disabled = disabled;
  detectionToggle.disabled = disabled;
  sendingToggle.disabled = disabled;
  retargetingSelect.disabled = disabled;
}

function resetRuntimeDisplay() {
  emergencyLatched = false;
  emergencyRequested = false;
  pendingDetection = null;
  pendingSending = null;
  pendingRetargeting = null;
  sendingState.textContent = 'DISCONNECTED';
  sendingState.dataset.tone = 'danger';
  gestureState.textContent = 'Gesture: none';
  gestureLabel.textContent = '(未连接)';
  inputTracks.forEach((track) => setProgress(track, '0%'));
  jointTelemetry.replaceChildren();
  safetyBanner.hidden = true;
}

function createJointRow(joint) {
  const row = document.createElement('div');
  row.className = 'joint-row';
  row.dataset.joint = joint.name;

  const label = document.createElement('span');
  label.textContent = joint.name;
  label.title = joint.name;

  const track = document.createElement('span');
  track.className = 'joint-track';
  track.setAttribute('role', 'progressbar');
  track.setAttribute('aria-label', joint.name);
  track.setAttribute('aria-valuemin', '0');
  track.setAttribute('aria-valuemax', '100');
  track.append(document.createElement('span'));

  const output = document.createElement('output');
  row.append(label, track, output);
  return row;
}

function renderJoints(joints) {
  const currentNames = [...jointTelemetry.children].map((row) => row.dataset.joint);
  const nextNames = joints.map((joint) => joint.name);
  if (currentNames.join('\0') !== nextNames.join('\0')) {
    jointTelemetry.replaceChildren(...joints.map(createJointRow));
  }
  joints.forEach((joint, index) => {
    const row = jointTelemetry.children[index];
    setProgress(row.querySelector('.joint-track'), joint.width);
    row.querySelector('output').textContent = joint.value;
  });
}

function renderTelemetry(state) {
  if (!state?.telemetry) return;
  const view = window.rpHandTelemetry.buildTelemetryView(state);
  sendingState.textContent = view.status;
  sendingState.dataset.tone = view.statusTone;
  gestureState.textContent = view.gesture;
  gestureLabel.textContent = view.gestureLabel;
  Object.entries(view.inputs).forEach(([channel, width]) => {
    setProgress(inputTracks.get(channel), width);
  });
  renderJoints(view.joints);
  safetyBanner.textContent = view.banner;
  safetyBanner.hidden = view.banner.length === 0;
}

// 仅用于样式：进行中显示转圈，完成提示几秒后淡出，失败保持醒目。
function markResetTone(busy) {
  const text = resetStatus.textContent;
  let tone = 'done';
  if (busy) tone = 'busy';
  else if (/失败|中止|通信中断|已锁存急停/.test(text)) tone = 'error';
  if (resetStatus.dataset.tone !== tone) resetStatus.dataset.tone = tone;
}

function applyRuntimeState(state) {
  if (!state) return;
  stopButton.disabled = false;
  const stopped = state.safety_state === 'stopped';
  if (stopped) {
    emergencyRequested = false;
    emergencyLatched = true;
  } else if (!emergencyRequested) {
    emergencyLatched = false;
  }
  stopButton.dataset.latched = emergencyLatched ? 'true' : 'false';
  stopButton.setAttribute('aria-pressed', emergencyLatched ? 'true' : 'false');
  // Switch actions only once the backend acknowledges the stop, never on an old frame.
  if (!stopped || state.reset_message?.startsWith('恢复失败')) recoveryPending = false;
  recoveryButton.hidden = !stopped || resetPending || recoveryPending;
  stopButton.hidden = !recoveryButton.hidden;
  recoveryButton.disabled = recoveryButton.hidden || recoveryPending;
  const resetting = state.safety_state === 'homing';
  if (resetting || (stopped && /中止/.test(state.reset_message))) resetPending = false;
  const busy = resetting || resetPending;
  homeButton.disabled = emergencyRequested || busy;
  detectionToggle.disabled = stopped || busy;
  sendingToggle.disabled = stopped || busy;
  retargetingSelect.disabled = stopped || busy;
  if (resetting) pendingDetection = pendingSending = null;
  if (!resetPending) resetStatus.textContent = resetting ? (state.reset_message === '正在恢复控制…' ? state.reset_message : '正在重启控制…') : state.reset_message || '';
  markResetTone(busy);
  if (pendingDetection === state.detection_enabled) {
    pendingDetection = null;
  }
  // pending 值用于即时反馈点击；收到后端确认后，再由真实运行状态接管控件。
  if (pendingDetection === null) {
    detectionToggle.setAttribute(
      'aria-checked',
      state.detection_enabled ? 'true' : 'false',
    );
  }
  if (stopped) {
    pendingSending = null;
  } else if (pendingSending === state.sending) {
    pendingSending = null;
  }
  if (pendingSending === null) {
    sendingToggle.setAttribute('aria-checked', state.sending ? 'true' : 'false');
  }
  if (pendingRetargeting === state.retargeting_strategy) {
    pendingRetargeting = null;
  }
  if (
    pendingRetargeting === null
    && retargetingSelect.value !== state.retargeting_strategy
  ) {
    retargetingSelect.value = state.retargeting_strategy;
  }
  renderTelemetry(state);
}

function emergencyStop() {
  if (stopButton.disabled || emergencyRequested) return;
  resetPending = false;
  emergencyRequested = true;
  emergencyLatched = true;
  stopButton.dataset.latched = 'true';
  stopButton.setAttribute('aria-pressed', 'true');
  window.rpHand.sendCommand('emergency_stop');
}

function recoverControl() {
  if (!emergencyLatched || recoveryButton.disabled) return;
  recoveryPending = true;
  stopButton.hidden = false;
  recoveryButton.hidden = true;
  recoveryButton.disabled = true;
  window.rpHand.sendCommand('recover_control');
}

function homeMotors() {
  if (homeButton.disabled) return;
  recoveryButton.disabled = recoveryButton.hidden = true;
  stopButton.hidden = false;
  resetPending = true;
  resetStatus.textContent = '正在重启控制…';
  markResetTone(true);
  homeButton.disabled = true;
  window.rpHand.sendCommand('home_motors');
}

function toggleSending() {
  if (sendingToggle.disabled) return;
  pendingSending = sendingToggle.getAttribute('aria-checked') !== 'true';
  sendingToggle.setAttribute('aria-checked', pendingSending ? 'true' : 'false');
  window.rpHand.sendCommand('toggle_pause');
}

async function retryStartup(button = retryButton) {
  if (button.disabled || button.hidden) return;
  // Restarting the backend can reconnect and initialize the physical hand.
  // Require a deliberate user action instead of silently auto-retrying.
  const confirmed = window.confirm(
    '请确认摄像头已连接，并确保灵巧手周围无障碍物。是否重新启动 RP-Hand Gesture？',
  );
  if (!confirmed) return;

  button.disabled = true;
  try {
    const started = await window.rpHand.restartBackend();
    if (!started) button.disabled = false;
  } catch {
    if (button === panelRetry) {
      resetStatus.textContent = '无法请求重启，请重试';
      button.disabled = false;
      return;
    }
    startupProgress.fail(window.rpHandErrorState.buildFailureView({
      status: 'failed',
      errorCode: 'RUNTIME_ERROR',
      message: '无法请求后端重新启动',
      retryable: true,
    }));
  }
}

stopButton.addEventListener('click', emergencyStop);
recoveryButton.addEventListener('click', (event) => {
  if (event.detail <= 1) recoverControl(); // A double-click on Stop must not release it.
});
homeButton.addEventListener('click', homeMotors);
sendingToggle.addEventListener('click', toggleSending);
retryButton.addEventListener('click', () => retryStartup());
panelRetry.addEventListener('click', () => retryStartup(panelRetry));
exitButton.addEventListener('click', () => window.rpHand.exitApp());
detectionToggle.addEventListener('click', () => {
  pendingDetection = detectionToggle.getAttribute('aria-checked') !== 'true';
  detectionToggle.setAttribute('aria-checked', pendingDetection ? 'true' : 'false');
  window.rpHand.sendCommand('toggle_detection');
});
retargetingSelect.addEventListener('change', () => {
  pendingRetargeting = retargetingSelect.value;
  window.rpHand.sendCommand(`retargeting_${retargetingSelect.value}`);
});
frame.addEventListener('load', completeStartupOnce);
window.addEventListener('keydown', (event) => {
  if (event.repeat) return;
  const key = event.key.toLowerCase();
  if (key === 'q') window.rpHand.sendCommand('quit');
  if (key === 'e') emergencyStop();
  if (key === 'r') recoverControl();
  if (key === 'q' || key === 'e' || key === 'r') return;
  if (event.target.closest('button, select, input, textarea, a')) return;
  if (event.code === 'Space') {
    event.preventDefault();
    toggleSending();
  }
});

window.rpHand.onFrame(({ jpeg, state }) => {
  frame.src = `data:image/jpeg;base64,${jpeg}`;
  startupProgress.setAtLeast(96);
  applyRuntimeState(state);
  processState.hidden = true;
});

window.rpHand.onProcessState((state) => {
  if (state.replacement) {
    panelRetry.hidden = !(state.status === 'failed' && state.retryable);
    panelRetry.disabled = panelRetry.hidden;
    resetPending = false;
    setRuntimeControlsDisabled(true);
    recoveryButton.hidden = true;
    stopButton.hidden = false;
    emergencyLatched = false;
    stopButton.disabled = state.status === 'failed';
    resetStatus.textContent = state.status === 'failed'
      ? '重启失败' : '正在重启控制…';
    markResetTone(state.status !== 'failed');
    return;
  }
  if (state.status === 'starting') {
    if (
      startupScreen.hidden
      || startupScreen.dataset.state === 'error'
      || startupFinished
    ) {
      beginStartup();
    }
    const phaseProgress = {
      process: 20,
      config: 30,
      driver: 48,
      camera: 70,
    };
    startupProgress.setAtLeast(phaseProgress[state.phase] || 20);
    return;
  }
  if (state.status === 'ready') {
    startupProgress.setAtLeast(88);
    return;
  }
  if (state.status === 'stopped') return;
  if (state.status !== 'failed') return;

  setRuntimeControlsDisabled(true);
  resetRuntimeDisplay();
  const view = window.rpHandErrorState.buildFailureView(state);
  processState.textContent = view.message;
  processState.hidden = true;
  startupProgress.fail(view);
});

beginStartup();
