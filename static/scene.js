import * as T from 'three'
import { OrbitControls } from './vendor/OrbitControls.js'

const $ = (s) => document.querySelector(s)
const vec = (x, y, z) => new T.Vector3(x, y, z)
function transform(obj, p, q) {
  obj.position.fromArray(p)
  obj.quaternion.set(q[1], q[2], q[3], q[0])
}

export async function loadScene() {
  const res = await fetch('/scene')
  if (!res.ok) throw Error('无法获取模型')
  const buf = await res.arrayBuffer(),
    n = new DataView(buf).getUint32(0, true)
  const info = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)))
  let offset = 4 + n
  const geometries = {}
  for (const [id, [nv, nf]] of info.meshes) {
    const geo = new T.BufferGeometry()
    geo.setAttribute('position', new T.BufferAttribute(new Float32Array(buf, offset, nv), 3))
    offset += 4 * nv
    geo.setIndex(new T.BufferAttribute(new Uint32Array(buf, offset, nf), 1))
    offset += 4 * nf
    geometries[id] = geo
  }
  return { info, geometries }
}

export function viewport({ info, geometries }, move) {
  const stage = $('#stage'),
    scene = new T.Scene()
  const renderer = new T.WebGLRenderer({ antialias: true, alpha: true })
  renderer.setPixelRatio(Math.min(2, devicePixelRatio))
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = T.PCFSoftShadowMap
  stage.prepend(renderer.domElement)
  const camera = new T.PerspectiveCamera(34, 1, 0.005, 8)
  camera.up.set(0, 0, 1)
  const orbit = new OrbitControls(camera, renderer.domElement)
  orbit.minDistance = 0.16
  orbit.maxDistance = 1.7
  orbit.maxPolarAngle = Math.PI * 0.497
  const center = vec(0.145, 0, 0.135)
  let view = 'iso',
    dirty = true
  function pick(name) {
    view = name
    $('#plane').value = name === 'top' ? 'xy' : 'xz'
    orbit.target.copy(center)
    const direction = { iso: vec(0.48, -1, 0.45), front: vec(0, -1, 0.01), top: vec(0, -0.001, 1) }[name]
    camera.position
      .copy(center)
      .addScaledVector(direction.normalize(), Math.max(0.71, 0.91 / camera.aspect))
    orbit.update()
    document
      .querySelectorAll('[data-view]')
      .forEach((b) => b.classList.toggle('selected', b.dataset.view === name))
    dirty = true
  }
  for (const b of document.querySelectorAll('[data-view]')) b.onclick = () => pick(b.dataset.view)
  $('#focus').onclick = () => pick('iso')
  $('#full').onclick = () => stage.classList.toggle('big')
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') stage.classList.remove('big')
  })
  orbit.addEventListener('change', () => (dirty = true))
  new ResizeObserver(() => {
    const w = stage.clientWidth,
      h = stage.clientHeight
    renderer.setSize(w, h, false)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
    pick(view)
  }).observe(stage)

  scene.add(new T.HemisphereLight(0xf0f6ff, 0xae9f93, 1.65))
  const key = new T.DirectionalLight(0xfff6e4, 2.25)
  key.position.set(0.5, -0.45, 0.95)
  key.castShadow = true
  key.shadow.mapSize.set(1024, 1024)
  Object.assign(key.shadow.camera, {
    left: -0.65,
    right: 0.65,
    bottom: -0.65,
    top: 0.65,
    near: 0.1,
    far: 2.5,
  })
  key.shadow.bias = -0.0003
  key.shadow.normalBias = 0.00055
  scene.add(key)
  const rim = new T.DirectionalLight(0xeef6ff, 1.5)
  rim.position.set(-0.6, 0.5, 0.45)
  scene.add(rim)
  const floor = new T.Mesh(new T.PlaneGeometry(6, 6), new T.ShadowMaterial({ opacity: 0.16 }))
  floor.receiveShadow = true
  floor.position.z = -0.0002
  scene.add(floor)
  const grid = new T.GridHelper(4, 80, 0x91a1ae, 0xb3c0ca)
  grid.rotation.x = Math.PI / 2
  grid.material.transparent = true
  grid.material.opacity = 0.46
  scene.fog = new T.FogExp2(0xf0f3f5, 0.85)
  scene.add(grid)
  const bodies = {}
  const materials = [0xffb70a, 0x282e36].map(
    (color) =>
      new T.MeshStandardMaterial({
        color,
        roughness: 0.58,
        metalness: 0.13,
        flatShading: true,
        fog: false,
      }),
  )
  for (const g of info.shapes) {
    if (!bodies[g.body]) {
      bodies[g.body] = new T.Group()
      scene.add(bodies[g.body])
    }
    let geo = geometries[g.id]
    if (g.kind === 'BOX') geo = new T.BoxGeometry(...g.size.map((x) => 2 * x))
    if (g.kind === 'CYLINDER')
      geo = new T.CylinderGeometry(g.size[0], g.size[0], 2 * g.size[1], 32).rotateX(Math.PI / 2)
    const color = { block: 0x1285cb, zone: 0x70d3ad }[g.object]
    const part = new T.Mesh(
      geo,
      color ? new T.MeshStandardMaterial({ color, fog: false }) : materials[+g.dark],
    )
    transform(part, g.pos, g.quat)
    part.castShadow = part.receiveShadow = true
    bodies[g.body].add(part)
  }
  const tracer = new T.Line(
    new T.BufferGeometry(),
    new T.LineBasicMaterial({ color: 0xef531f, fog: false }),
  )
  tracer.visible = false
  scene.add(tracer)
  const points = [],
    tool = vec(0, 0, 0),
    goal = vec(0, 0, 0)
  const halo = new T.Mesh(
    new T.RingGeometry(0.009, 0.011, 40),
    new T.MeshBasicMaterial({
      color: 0xe44e15,
      side: T.DoubleSide,
      depthTest: false,
      transparent: true,
      fog: false,
    }),
  )
  scene.add(halo)
  $('#trail').onclick = () => {
    tracer.visible = !tracer.visible
    $('#trail').setAttribute('aria-pressed', tracer.visible)
    dirty = true
  }
  const axes = [vec(1, 0, 0), vec(0, 1, 0), vec(0, 0, 1)]
  // Capture the marker independently of OrbitControls. Preserve the grab offset.
  const marker = $('#marker'),
    ray = new T.Raycaster(),
    plane = new T.Plane()
  let drag
  function hit(e) {
    const rect = stage.getBoundingClientRect()
    ray.setFromCamera(
      new T.Vector2(
        ((e.clientX - rect.left) * 2) / rect.width - 1,
        1 - ((e.clientY - rect.top) * 2) / rect.height,
      ),
      camera,
    )
    return ray.ray.intersectPlane(plane, new T.Vector3())
  }
  marker.onpointerdown = (e) => {
    if (drag || e.button !== 0) return
    const normal = axes[['yz', 'xz', 'xy'].indexOf($('#plane').value)]
    if (Math.abs(camera.getWorldDirection(new T.Vector3()).dot(normal)) < 0.08) {
      $('#loading').textContent = '请先旋转视角或切换拖动平面'
      $('#loading').hidden = false
      setTimeout(() => ($('#loading').hidden = true), 2000)
      return
    }
    plane.setFromNormalAndCoplanarPoint(normal, tool)
    const start = hit(e)
    if (!start) return
    drag = { id: e.pointerId, offset: tool.clone().sub(start) }
    marker.setPointerCapture(e.pointerId)
    orbit.enabled = false
  }
  marker.onpointermove = (e) => {
    if (drag?.id !== e.pointerId) return
    const p = hit(e)
    if (p) move(p.add(drag.offset).toArray())
  }
  marker.onlostpointercapture = () => {
    drag = null
    orbit.enabled = true
  }
  function render() {
    requestAnimationFrame(render)
    if (!dirty) return
    dirty = false
    halo.quaternion.copy(camera.quaternion)
    renderer.render(scene, camera)
    const point = tool.clone().project(camera)
    const marker = $('#marker')
    marker.style.display = Math.abs(point.z) <= 1 ? 'block' : 'none'
    marker.classList.toggle('flip', (1 - point.x) * stage.clientWidth * 0.5 < 88)
    marker.style.left = (1 + point.x) * 50 + '%'
    marker.style.top = (1 - point.y) * 50 + '%'
    const inv = camera.quaternion.clone().invert()
    $('#compass').innerHTML =
      axes
        .map((axis, i) => {
          const v = axis.clone().applyQuaternion(inv),
            color = ['#d44941', '#168360', '#2b6cce'][i]
          return (
            '<g fill="' +
            color +
            '"><path d="M47 47 l' +
            v.x * 27 +
            ' ' +
            -v.y * 27 +
            '" stroke="' +
            color +
            '" stroke-width="2"/><text x="' +
            (47 + v.x * 37) +
            '" y="' +
            (51 - v.y * 37) +
            '" text-anchor="middle" font-family="monospace" font-size="12" font-weight="bold">' +
            'XYZ'[i] +
            '</text></g>'
          )
        })
        .join('') + '<circle cx="47" cy="47" r="3" fill="#31404a"/>'
  }
  render()
  let previous
  return (state) => {
    if (previous && state.time < previous.time) points.length = 0
    if (
      previous &&
      previous.time <= state.time &&
      state.bodies.at(-1).every((x, i) => Math.abs(x - previous.bodies.at(-1)[i]) < 0.00001) &&
      state.angles.every((a, i) => Math.abs(a - previous.angles[i]) < 0.001) &&
      state.target.every((a, i) => a === previous.target[i])
    )
      return
    previous = state
    for (const [id, obj] of Object.entries(bodies)) {
      const b = state.bodies[id]
      transform(obj, b, b.slice(3))
    }
    tool.fromArray(state.actual).multiplyScalar(0.001)
    goal.fromArray(state.target).multiplyScalar(0.001)
    halo.position.copy(goal)
    halo.visible = state.error > 2
    if (!points.length || tool.distanceTo(points.at(-1)) > 0.001) {
      points.push(tool.clone())
      if (points.length > 400) points.shift()
      tracer.geometry.dispose()
      tracer.geometry = new T.BufferGeometry().setFromPoints(points)
    }
    dirty = true
  }
}
