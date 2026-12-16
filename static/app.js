import { loadScene, viewport } from './scene.js'
const $ = (s) => document.querySelector(s)
const paths = {
  pause: 'M8 5v14M16 5v14',
  play: 'M7 4l12 8-12 8z',
  reset: 'M3 10a9 9 0 1 1 2 8M3 4v6h6',
  target: 'M12 2v5m0 10v5M2 12h5m10 0h5M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0M12 11v2',
  focus: 'M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  full: 'M14 3h7v7m0-7-7 7M3 14v7h7m-7 0 7-7',
  trail: 'M4 6h12a3 3 0 0 1 0 6H8a3 3 0 0 0 0 6h12M4 5v2m16 10v2',
  chart: 'M2 12h5l3-9 4 18 3-9h5',
  download: 'M12 3v13m5-5-5 5-5-5m-3 4v6h16v-6',
}
const icon = (name) =>
  '<i><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="' +
  paths[name] +
  '"/></svg></i>'
document.querySelectorAll('[data-icon]').forEach((i) => (i.outerHTML = icon(i.dataset.icon)))
let pending = {},
  updateScene,
  targets = [],
  preset,
  connected = false
const fields = [],
  meters = []
function setControls(values) {
  targets = [...values]
  fields.forEach(({ range, num }, i) => {
    const v = values[i]
    range.value = v
    if (document.activeElement !== num) num.value = v
    range.style.setProperty('--v', (100 * (v - range.min)) / (range.max - range.min) + '%')
  })
}
let waypoints = [],
  latest,
  messageTimer
function message(text) {
  $('#message').textContent = text
  clearTimeout(messageTimer)
  messageTimer = setTimeout(() => ($('#message').textContent = ''), 5000)
}
function issue(cmd) {
  if (!connected) return
  pending = cmd
}
function send(values) {
  setControls(values)
  pending = { target: targets }
}
function build(info) {
  $('#engine').textContent = 'MuJoCo ' + info.version + ' · ' + info.hz + ' Hz'
  preset = [info.home, [240, 100, 230, 25, 0, 45], [280, -120, 105, 55, 0, 20]]
  const names = ['X', 'Y', 'Z', '俯仰', '滚转', '开度']
  const labels = ['肩部旋转', '肩部抬升', '肘部屈伸', '腕部俯仰', '腕部滚转', '夹爪']
  info.limits.forEach(([min, max], i) => {
    const row = document.createElement('div')
    row.className = 'row'
    row.innerHTML =
      '<label for="s' +
      i +
      '" class="' +
      (i < 3 ? 'coord' : '') +
      '">' +
      names[i] +
      '</label><input type="range" id="s' +
      i +
      '"><input type="number" aria-label="' +
      names[i] +
      ' 数值">'
    const [range, num] = row.querySelectorAll('input')
    fields.push({ range, num })
    for (const el of [range, num]) Object.assign(el, { min, max, step: 1 })
    function change(v) {
      const next = [...targets]
      next[i] = v
      send(next)
    }
    range.oninput = () => change(+range.value)
    num.onchange = () => {
      const v = Number.isFinite(num.valueAsNumber)
        ? Math.max(min, Math.min(max, Math.round(num.valueAsNumber)))
        : targets[i]
      num.value = v
      change(v)
    }
    num.onkeydown = (e) => {
      if (e.key === 'Enter') num.blur()
    }
    $(i < 3 ? '#position' : i < 5 ? '#rotation' : '#jaw').append(row)
    const meter = document.createElement('div')
    meter.className = 'meter'
    meter.innerHTML =
      '<small><b>J' +
      (i + 1) +
      '</b>' +
      labels[i] +
      '</small><output>—</output><div class="track"></div>'
    $('#meters').append(meter)
    meters.push(meter)
  })
  document
    .querySelectorAll('[data-pose]')
    .forEach((b) => (b.onclick = () => send(preset[b.dataset.pose])))
  $('#reset').onclick = () => {
    pending = { reset: true }
    setControls(info.home)
  }
  setControls(info.home)
  $('#demo').onclick = () => {
    waypoints = info.pick
    list()
    $('#curve').value = '0'
    $('#curve').onchange()
    $('#speed').value = 100
    $('#acc').value = 400
    issue({ demo: true })
  }
}

function enable(value) {
  connected = value
  for (const el of document.querySelectorAll('fieldset,#pause,#reset')) el.disabled = !value
}
function show(s) {
  $('#blockstate').textContent =
    (s.placed ? '放置成功' : s.cube[2] > 35 ? '已抬升' : '方块') +
    '  ·  Z ' +
    s.cube[2].toFixed(1) +
    ' mm'
  renderCapture(s.recording, s.export)
  $('#bridge').hidden = !s.bridge
  $('#bridgeMode').textContent = s.bridge === 'live' ? '真机 · 单步模式' : '模拟桥接 · 无硬件'
  latest = s
  $('#progress').textContent = s.motion.active
    ? Math.round(100 * (1 - s.motion.left / s.motion.total)) + '%'
    : s.motion.total
      ? '已完成'
      : '待命'
  $('#play').disabled = s.motion.active
  $('#halt').disabled = !s.motion.active

  if (!connected) enable(true)
  if (!Object.keys(pending).length && s.target.some((v, i) => v !== targets[i])) setControls(s.target)
  $('#online').className = s.paused ? 'status' : 'status good'
  $('#online').textContent = s.paused ? '已暂停' : '仿真中'
  if ($('#pause').dataset.paused !== String(s.paused)) {
    $('#pause').innerHTML = s.paused ? icon('play') + '继续' : icon('pause') + '暂停'
    $('#pause').dataset.paused = s.paused
    $('#pause').onclick = () => (pending.paused = !s.paused)
  }
  $('#ik').className = 'tag' + (s.reachable ? '' : ' warn')
  $('#ik').textContent = !s.reachable
    ? 'IK 无解'
    : s.contact
      ? '检测到接触'
      : s.paused
        ? 'IK 已解算'
        : s.error < 1
          ? 'IK 已收敛'
          : 'IK 跟踪中'
  $('#notice').textContent = s.reachable
    ? ''
    : '目标超出工作范围或发生碰撞，保留上次有效指令。请调整位置或俯仰角。'
  for (const [i, k] of ['x', 'y', 'z'].entries()) $('#' + k).value = (+s.actual[i].toFixed(1)).toFixed(1)
  $('#error').value = s.error.toFixed(2)
  $('#error').style.color = s.error > 1 ? 'var(--accent)' : ''
  $('#clock').textContent = 'T + ' + s.time.toFixed(2) + ' s'
  s.angles.forEach((v, i) => {
    const [lo, hi] = jointLimits[i]
    meters[i].querySelector('output').value = v.toFixed(1) + '°'
    meters[i].style.setProperty('--v', Math.max(0, Math.min(100, (100 * (v - lo)) / (hi - lo))) + '%')
  })
  updateScene?.(s)
}
async function sync() {
  const cmd = pending
  pending = {}
  try {
    const res = await fetch('/api', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(cmd),
      signal: AbortSignal.timeout(5000),
    })
    if (res.status === 400 || res.status === 409) {
      message(await res.text())
      setTimeout(sync, 40)
      return
    }
    if (!res.ok) throw Error('HTTP ' + res.status)
    show(await res.json())
  } catch (err) {
    enable(false)
    $('#online').className = 'status'
    $('#online').textContent = '重连中'
    $('#ik').textContent = '已断开'
    console.error(err)
  }
  setTimeout(sync, connected ? (document.hidden ? 500 : 33) : 1200)
}
let jointLimits
try {
  const model = await loadScene()
  jointLimits = model.info.joints
  build(model.info)
  try {
    updateScene = viewport(model, (point) => {
      if (!connected) return
      const next = [...targets]
      point.forEach((v, i) => {
        const [lo, hi] = model.info.limits[i]
        next[i] = Math.max(lo, Math.min(hi, Math.round(v * 1000)))
      })
      send(next)
    })
    $('#loading').hidden = true
  } catch (e) {
    console.error(e)
    $('#loading').textContent = '3D 视图需要 WebGL 2，数值控制仍可使用。'
  }
  sync()
} catch (e) {
  console.error(e)
  $('#loading').textContent = '模型载入失败，请刷新页面重试。'
}

document.querySelectorAll('[data-mode]').forEach(
  (b) =>
    (b.onclick = () => {
      for (const div of document.querySelectorAll('.mode')) div.hidden = div.id !== b.dataset.mode
      for (const tab of document.querySelectorAll('[data-mode]'))
        tab.classList.toggle('chosen', tab === b)
    }),
)
function list() {
  $('#points').replaceChildren()
  waypoints.forEach((p, i) => {
    const li = document.createElement('li'),
      button = document.createElement('button')
    li.textContent = p.map(Math.round).join('  ')
    button.textContent = '×'
    button.setAttribute('aria-label', '删除第 ' + (i + 1) + ' 个点')
    button.onclick = () => {
      waypoints.splice(i, 1)
      list()
    }
    li.append(button)
    $('#points').append(li)
  })
}
$('#append').onclick = () => {
  if (!latest?.reachable || latest.motion.active) return message('请先移动到可达的目标并等待轨迹结束')
  if (waypoints.length >= 20) return message('最多 20 个点')
  waypoints.push([...targets])
  list()
}
$('#sample').onclick = () => {
  waypoints = [[320, 60, 180, 35, 20, 45], [240, 100, 230, 25, 0, 45], [...preset[0]]]
  list()
}
$('#clear').onclick = () => {
  waypoints = []
  list()
}
$('#curve').onchange = () => ($('#sag').disabled = !+$('#curve').value)
$('#play').onclick = () => {
  if (!waypoints.length) return message('请先添加路径点或载入示例')
  if ($('#trail').getAttribute('aria-pressed') === 'false') $('#trail').click()
  issue({
    path: {
      points: waypoints,
      speed: +$('#speed').value,
      acceleration: +$('#acc').value,
      arc: +$('#curve').value * +$('#sag').value,
    },
  })
}
$('#halt').onclick = () => issue({ stop: true })
async function preview() {
  if (!$('#vision').hidden && !document.hidden && connected) {
    try {
      const mode = $('#depth').value
      await Promise.all(
        ['front', 'wrist_cam'].map(async (name) => {
          const el = $('#' + name)
          const res = await fetch('/camera/' + name + '?depth=' + mode)
          if (!res.ok) throw Error('相机未就绪，请检查 EGL 配置')
          const prev = el.src
          el.src = URL.createObjectURL(await res.blob())
          if (prev) URL.revokeObjectURL(prev)
        }),
      )
      $('#sensor').textContent = '256 × 192 · 深度预览近白远黑，1 m 截止'
    } catch (e) {
      $('#sensor').textContent = e.message
    }
  }
  setTimeout(preview, 250)
}
preview()
let savedKey = ''
function renderCapture(r, job) {
  const busy = job.phase === 'rendering'
  $('#recBadge').hidden = !r.active
  $('#recBadge').textContent = '● REC  ' + (r.frames / r.fps).toFixed(1) + ' s'
  $('#recState').textContent = r.full ? '已录满' : r.active ? r.frames + ' 帧' : '10 Hz'
  $('#capacity').textContent = r.saved + ' / ' + r.limit + ' 帧'
  $('#record').textContent = r.active ? '结束并保存' : '开始录制'
  $('#record').disabled = busy || r.saved >= r.limit
  $('#auto').disabled = busy || r.active || r.limit - r.saved < 82
  $('#task').disabled = r.active
  $('#export').disabled = busy || !r.saved || r.active
  $('#packing').hidden = !busy
  $('#packing').max = job.total || 1
  $('#packing').value = job.done || 0
  $('#getFile').hidden = job.phase !== 'ready'
  $('#packingState').textContent = {
    rendering: '渲染中 ' + job.done + ' / ' + job.total + ' 帧',
    ready: '已生成 ' + job.total + ' 帧。修改片段后请重新生成。',
    failed: '生成失败，请检查 EGL 依赖和服务器日志。可重新生成。',
    idle: '片段仅保存在当前服务器，请及时下载。',
  }[job.phase]
  const key = JSON.stringify(r.episodes)
  if (savedKey !== key) {
    savedKey = key
    $('#episodes').replaceChildren()
    r.episodes.forEach((ep, i) => {
      const div = document.createElement('div'),
        label = document.createElement('span'),
        del = document.createElement('button')
      label.textContent = i + 1 + ' · ' + ep.frames + ' 帧 · ' + ep.task
      label.title = ep.task
      del.textContent = '删除'
      del.onclick = () => {
        if (confirm('删除此片段？本地片段无法撤销。')) issue({ remove: ep.id })
      }
      const review = document.createElement('button')
      review.textContent = '回看'
      review.onclick = () => openClip(ep, r.fps)
      div.append(label, review, del)
      $('#episodes').append(div)
    })
  }
}
$('#record').onclick = () =>
  issue(latest?.recording.active ? { finish: true } : { record: $('#task').value })
$('#auto').onclick = () => issue({ capture_demo: true })
$('#export').onclick = () => issue({ export: $('#withDepth').checked })
$('#recBadge').onclick = () => $('[data-mode=capture]').click()

async function jog(read) {
  const step = $('#jog'),
    box = $('#readback')
  step.disabled = true
  $('#read').disabled = true
  try {
    const res = await fetch('/jog', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(read ? { read: true } : { step: latest.target }),
      signal: AbortSignal.timeout(3000),
    })
    if (!res.ok) throw Error(await res.text())
    const state = await res.json()
    box.textContent = 'J1–5 (°) / 夹爪 (%)   ' + state.position.map((v) => v.toFixed(1)).join('  ')
    step.disabled = false
  } catch (e) {
    box.textContent = e.message
  } finally {
    $('#read').disabled = false
  }
}
$('#jog').onclick = () => jog(false)
$('#read').onclick = () => jog(true)
const dialog = $('#review'),
  scrub = $('#scrub'),
  stats = $('#frameStats')
let clip,
  desired = null,
  reviewBusy = false
function openClip(ep, fps) {
  clip = { ...ep, fps }
  $('#clipTitle').textContent = ep.task
  scrub.max = ep.frames - 1
  scrub.value = 0
  dialog.showModal()
  scrub.oninput()
}
$('#closeReview').onclick = () => dialog.close()
$('#prevFrame').onclick = () => {
  scrub.stepDown()
  scrub.oninput()
}
$('#nextFrame').onclick = () => {
  scrub.stepUp()
  scrub.oninput()
}
scrub.oninput = async () => {
  desired = +scrub.value
  scrub.style.setProperty('--v', (100 * desired) / (+scrub.max || 1) + '%')
  if (reviewBusy) return
  reviewBusy = true
  while (dialog.open && desired !== null) {
    const j = desired,
      id = clip.id
    desired = null
    stats.textContent = '正在加载第 ' + (j + 1) + ' 帧…'
    try {
      const res = await fetch('/review/' + id + '/' + j)
      if (!res.ok) throw Error('无法渲染该帧，请检查相机环境')
      const frame = await res.json()
      if (id !== clip.id || desired !== null) continue
      dialog
        .querySelectorAll('img')
        .forEach((img, i) => (img.src = 'data:image/png;base64,' + frame.images[i]))
      const display = (a) => a.map((x) => x.toFixed(1)).join('  ')
      stats.textContent = [
        j +
          1 +
          ' / ' +
          clip.frames +
          '   ·   ' +
          (j / clip.fps).toFixed(1) +
          ' s   ·   方块 Z ' +
          frame.height.toFixed(1) +
          ' mm',
        '末端 mm   ' + display(frame.eef),
        '观测   ' + display(frame.actual),
        '动作   ' + display(frame.action),
      ].join('\n')
    } catch (e) {
      stats.textContent = e.message
    }
  }
  reviewBusy = false
}
