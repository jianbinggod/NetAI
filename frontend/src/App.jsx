import { useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { api } from './api.js'
import { agentCall, loadAgentCfg, saveAgentCfg } from './agent.js'

const RISK = { low: '低风险', medium: '中风险', high: '高风险' }
const KIND = { plan: '计划', exec: '下发', dryrun: '试运行', cli: 'CLI', connect: '连接' }

async function post(path, body) {
  const res = await fetch(api(path), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || res.statusText)
  return data
}

async function readStream(res, onEvent) {
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const chunk = await reader.read()
    if (chunk.done) break
    buffer += decoder.decode(chunk.value, { stream: true })
    const parts = buffer.split('\n\n')
    buffer = parts.pop() || ''
    for (const part of parts) {
      const line = part.trim()
      if (!line.startsWith('data:')) continue
      const raw = line.slice(5).trim()
      if (raw === '[DONE]') continue
      try {
        onEvent(JSON.parse(raw))
      } catch (e) {
        /* 坏帧忽略 */
      }
    }
  }
}

function timeText(ts) {
  return new Date(ts * 1000).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}

function ProgressBar({ progress, label }) {
  const total = progress && progress.total ? progress.total : 0
  const cur = progress && progress.current ? progress.current : 0
  const pct = total ? Math.round((cur / total) * 100) : 0
  return (
    <div className="progress">
      <div className={total ? 'barfill' : 'barfill indet'} style={total ? { width: pct + '%' } : undefined} />
      <span className="ptext">{label}{total ? ' ' + cur + '/' + total + ' · ' + pct + '%' : ''}</span>
    </div>
  )
}

function Topology({ topo, selected, onToggle }) {
  const nodes = topo.nodes || []
  if (nodes.length === 0) return null

  const w = 300
  const h = 120
  const step = nodes.length > 1 ? (w - 80) / (nodes.length - 1) : 0
  const pos = {}
  nodes.forEach((n, i) => {
    pos[n.key] = { x: 40 + i * step, y: 55 }
  })

  const edges = (topo.links || []).filter((l) => pos[l.from_key] && pos[l.to_key])

  return (
    <svg className="topo" viewBox={'0 0 ' + w + ' ' + h}>
      {edges.map((e, i) => (
        <g key={i}>
          <line
            className={e.source === 'lldp' ? 'topo-link lldp' : 'topo-link'}
            x1={pos[e.from_key].x}
            y1={pos[e.from_key].y}
            x2={pos[e.to_key].x}
            y2={pos[e.to_key].y}
          />
          <text
            className="topo-port"
            x={(pos[e.from_key].x + pos[e.to_key].x) / 2}
            y={pos[e.from_key].y - 8}
            textAnchor="middle"
            fontSize="6"
          >
            {String(e.local_port || '').replace('GigabitEthernet', 'GE')}
            {(e.count || 1) > 1 ? ' ×' + e.count : ''}
          </text>
        </g>
      ))}
      {nodes.map((n) => {
        const on = selected.includes(n.id)
        return (
          <g key={n.key} className={on ? 'topo-node on' : 'topo-node'} onClick={() => onToggle(n.id)}>
            <circle cx={pos[n.key].x} cy={pos[n.key].y} r="15" />
            <text x={pos[n.key].x} y={pos[n.key].y + 3} textAnchor="middle" fontSize="8">
              {n.key}
            </text>
            {n.stp_root && (
              <text className="topo-root" x={pos[n.key].x} y={pos[n.key].y + 27} textAnchor="middle" fontSize="6">
                {'ROOT ' + (n.stp_roots || []).join(',')}
              </text>
            )}
            {n.ospf_rid && (
              <text className="topo-rid" x={pos[n.key].x} y={pos[n.key].y - 21} textAnchor="middle" fontSize="6">
                {n.ospf_rid}
              </text>
            )}
          </g>
        )
      })}
    </svg>
  )
}

export default function App() {
  const [devices, setDevices] = useState([])
  const [topo, setTopo] = useState({ nodes: [], links: [] })
  const [deviceId, setDeviceId] = useState('')
  const [selected, setSelected] = useState([])
  const [health, setHealth] = useState(null)
  const [settings, setSettings] = useState(null)
  const [items, setItems] = useState([])
  const [history, setHistory] = useState([])
  const [openHist, setOpenHist] = useState(null)
  const [cliLines, setCliLines] = useState([])
  const [cliInput, setCliInput] = useState('')
  const [instruction, setInstruction] = useState('')
  const [busy, setBusy] = useState(false)
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState(null)
  const [error, setError] = useState('')

  const [agent, setAgent] = useState({ enabled: false, url: 'http://127.0.0.1:8787' })
  const [agentOk, setAgentOk] = useState(false)
  const [agentSession, setAgentSession] = useState('')
  const [cliPrompt, setCliPrompt] = useState('')
  const [morePending, setMorePending] = useState(false)
  const cancelRef = useRef(false)
  const cmdHistory = useRef([])
  const histIdx = useRef(-1)
  const convRef = useRef([])
  const lastConfigRef = useRef('')
  const sessionsRef = useRef({})
  const configsRef = useRef({})
  const promptsRef = useRef({})
  const protoRef = useRef({})
  const vocab = useRef(
    new Set([
      'display', 'system-view', 'interface', 'quit', 'return', 'vlan', 'ip', 'undo',
      'save', 'ping', 'tracert', 'shutdown', 'description', 'sysname', 'stp', 'ospf',
      'bgp', 'acl', 'nat', 'dhcp', 'aaa', 'ssh', 'telnet', 'screen-length',
      'display vlan', 'display interface brief', 'display current-configuration',
      'display ip routing-table', 'display version', 'display port vlan',
      'interface Vlanif', 'port link-type', 'port default vlan',
    ])
  )

  const [showSettings, setShowSettings] = useState(false)
  const [draft, setDraft] = useState({ base_url: '', model: '', api_key: '' })
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState(null)

  const [showDev, setShowDev] = useState(false)
  const [devDraft, setDevDraft] = useState(null)
  const [devTest, setDevTest] = useState(null)
  const [devBusy, setDevBusy] = useState(false)

  const chatRef = useRef(null)
  const termRef = useRef(null)
  const cliInputRef = useRef(null)
  const abortRef = useRef(null)
  const runIdRef = useRef('')

  const device = devices.find((d) => d.id === deviceId)
  const connected = agent.enabled
    ? Boolean(agentSession)
    : Boolean(health && health.sessions && health.sessions[deviceId])
  const showProgress = settings ? settings.ui.progress : true

  useEffect(() => {
    const cfg = loadAgentCfg()
    setAgent(cfg)
    if (cfg.enabled) {
      agentCall(cfg.url, '/health')
        .then((r) => setAgentOk(Boolean(r.ok)))
        .catch(() => setAgentOk(false))
    }
  }, [])

  useEffect(() => {
    fetch(api('/api/health')).then((r) => r.json()).then(setHealth).catch(() => setHealth({ ok: false }))
    fetch(api('/api/settings')).then((r) => r.json()).then(applySettings).catch(() => {})
    fetch(api('/api/devices'))
      .then((r) => r.json())
      .then((list) => {
        setDevices(list)
        if (list.length) {
          setDeviceId((cur) => cur || list[0].id)
          setSelected((cur) => (cur.length ? cur : [list[0].id]))
        }
      })
      .catch(() => setError('无法连接后端'))
  }, [])

  useEffect(() => {
    if (devices.length === 0) return
    loadTopology()
  }, [devices])

  // 选中设备即自动建会话并刷新拓扑，不需要用户做任何操作
  useEffect(() => {
    if (!agent.enabled || selected.length === 0) return
    let cancelled = false
    const timer = setTimeout(async () => {
      for (const id of selected) {
        if (cancelled) break
        if (sessionsRef.current[id]) continue
        try {
          await ensureSessionFor(id)
        } catch (e) {
          /* 设备不可达就跳过，不影响其他设备 */
        }
      }
      if (!cancelled) loadTopology()
    }, 250)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [selected, agent.enabled])

  useEffect(() => {
    if (!deviceId) return
    // 会话和 CLI 记录都保留：切换设备只是换视角，不销毁任何东西
    setAgentSession(sessionsRef.current[deviceId] || '')
    setCliPrompt(promptsRef.current[deviceId] || '')
    lastConfigRef.current = ''
    setItems((cur) => cur)
    setCliLines((cur) => {
      if (cur.length === 0) return cur
      const dev = devices.find((d) => d.id === deviceId)
      return cur.concat([{ level: 'muted', text: '── 切换到 ' + (dev ? dev.name : deviceId) + ' ──' }])
    })
    setProgress(null)
    loadHistory(deviceId)
  }, [deviceId])

  useEffect(() => {
    if (chatRef.current) chatRef.current.scrollTop = chatRef.current.scrollHeight
  }, [items, progress])

  useEffect(() => {
    if (termRef.current) termRef.current.scrollTop = termRef.current.scrollHeight
  }, [cliLines])

  function applySettings(s) {
    setSettings(s)
    setDraft({ base_url: s.llm.base_url, model: s.llm.model, api_key: '' })
  }

  async function refreshHealth() {
    try {
      setHealth(await fetch(api('/api/health')).then((r) => r.json()))
    } catch (e) {
      /* 忽略 */
    }
  }

  async function loadHistory(id) {
    try {
      const r = await fetch(api('/api/history?limit=60&device_id=' + encodeURIComponent(id || deviceId)))
      setHistory(await r.json())
    } catch (e) {
      setHistory([])
    }
  }

  async function saveSettingsForm() {
    const patch = { llm_base_url: draft.base_url, llm_model: draft.model }
    if (draft.api_key.trim()) patch.llm_api_key = draft.api_key.trim()
    try {
      const s = await fetch(api('/api/settings'), {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      }).then((r) => r.json())
      applySettings(s)
      setTestResult({ ok: true, message: '已保存', latency_ms: 0 })
      refreshHealth()
    } catch (e) {
      setTestResult({ ok: false, message: String(e.message || e), latency_ms: 0 })
    }
  }

  async function testApi() {
    setTesting(true)
    setTestResult(null)
    try {
      await saveSettingsForm()
      const r = await post('/api/settings/test', {})
      setTestResult(r)
    } catch (e) {
      setTestResult({ ok: false, message: String(e.message || e), latency_ms: 0 })
    } finally {
      setTesting(false)
    }
  }

  async function toggleUi(key) {
    const next = !settings.ui[key]
    const map = { progress: 'ui_progress', compact: 'ui_compact', review: 'ai_review' }
    const body = {}
    body[map[key] || key] = next
    const s = await fetch(api('/api/settings'), {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => r.json())
    setSettings(s)
  }

  function applyPreset(e) {
    const id = e.target.value
    const p = (settings.presets || []).find((x) => x.id === id)
    if (!p) return
    setDraft((d) => ({ ...d, base_url: p.base_url, model: p.models[0] || d.model }))
  }

  function push(item) {
    setItems((cur) => cur.concat([item]))
  }

  function updateAgent(patch) {
    const next = { ...agent, ...patch }
    setAgent(next)
    saveAgentCfg(next)
    if (next.enabled) {
      agentCall(next.url, '/health')
        .then((r) => setAgentOk(Boolean(r.ok)))
        .catch(() => setAgentOk(false))
    } else {
      setAgentOk(false)
      if (agentSession) {
        agentCall(next.url, '/close', { session: agentSession }).catch(() => {})
        setAgentSession('')
        setCliPrompt('')
      }
    }
  }

  async function ensureAgentSession() {
    if (!agent.enabled) throw new Error('未启用本地代理')
    if (agentSession) return agentSession
    const cred = await fetch(api('/api/devices/' + encodeURIComponent(deviceId) + '/credentials')).then((r) => r.json())
    const r = await agentCall(agent.url, '/connect', cred)
    setAgentSession(r.session)
    sessionsRef.current[deviceId] = r.session
    if (r.prompt) {
      promptsRef.current[deviceId] = r.prompt
      setCliPrompt(r.prompt)
    }
    return r.session
  }

  async function loadTopology() {
    const lldp = {}
    const ospf = {}
    const stp = {}
    if (agent.enabled) {
      // 先确保每台设备都有会话：刚启动时 sessionsRef 是空的，
      // 只遍历已有会话会导致采集不到任何 LLDP，拓扑只剩孤立节点。
      const allIds = devices.map((d) => d.id)
      for (let i = 0; i < allIds.length; i += 3) {
        await Promise.all(
          allIds.slice(i, i + 3).map(async (id) => {
            if (sessionsRef.current[id]) return
            try {
              await ensureSessionFor(id)
            } catch (e) {
              /* 连不上就跳过，拓扑里会标为采集失败 */
            }
          })
        )
      }

      // 设备之间并行；同一台设备内串行（共用一条 telnet 会话）
      await Promise.all(
        Object.keys(sessionsRef.current).map(async (id) => {
          let sid = sessionsRef.current[id]

          // 会话可能已被设备空闲断开：失败就重连一次再采
          const reconnect = async () => {
            const dead = sessionsRef.current[id]
            delete sessionsRef.current[id]
            if (dead) {
              agentCall(agent.url, '/close', { session: dead }).catch(() => {})
            }
            sid = await ensureSessionFor(id)
          }

          const grab = async (command) => {
            for (let attempt = 0; attempt < 2; attempt++) {
              try {
                const r = await agentCall(agent.url, '/exec', { session: sid, command })
                return r.output || ''
              } catch (e) {
                if (attempt === 0) {
                  try {
                    await reconnect()
                  } catch (e2) {
                    return ''
                  }
                }
              }
            }
            return ''
          }

          if (!configsRef.current[id]) {
            const cfg = await grab('display current-configuration')
            if (cfg) configsRef.current[id] = cfg
          }
          const l = await grab('display lldp neighbor brief')
          const o = await grab('display ospf peer brief')
          const s = await grab('display stp brief')
          if (l) lldp[id] = l
          if (o) ospf[id] = o
          if (s) stp[id] = s
          protoRef.current[id] = {
            ospf: o || (protoRef.current[id] || {}).ospf || '',
            stp: s || (protoRef.current[id] || {}).stp || '',
          }
        })
      )
    }
    try {
      const t = await post('/api/topology', {
        configs: configsRef.current,
        lldp: lldp,
        ospf: ospf,
        stp: stp,
      })
      setTopo(t)
    } catch (e) {
      /* 拓扑推断失败不影响主流程 */
    }
  }

  async function ensureSessionFor(id) {
    if (sessionsRef.current[id]) return sessionsRef.current[id]
    const cred = await fetch(api('/api/devices/' + encodeURIComponent(id) + '/credentials')).then((r) => r.json())
    const r = await agentCall(agent.url, '/connect', cred)
    sessionsRef.current[id] = r.session
    if (r.prompt) promptsRef.current[id] = r.prompt
    if (id === deviceId) {
      setAgentSession(r.session)
      if (r.prompt) setCliPrompt(r.prompt)
    }
    return r.session
  }

  async function configFor(id) {
    if (configsRef.current[id]) return configsRef.current[id]
    const sid = await ensureSessionFor(id)
    const snap = await agentCall(agent.url, '/snapshot', { session: sid })
    configsRef.current[id] = snap.config || ''
    return configsRef.current[id]
  }

  function harvest(text) {
    const re = /(GigabitEthernet\d+\/\d+\/\d+|Ethernet\d+\/\d+\/\d+|Vlanif\d+)/g
    const found = String(text || '').match(re) || []
    for (const w of found) vocab.current.add(w)
  }

  function completeInput() {
    const value = cliInput
    const m = value.match(/(\S*)$/)
    const frag = m ? m[1] : ''
    if (!frag) return
    const pool = Array.from(vocab.current)
    const matches = pool.filter((w) => w.startsWith(frag) && w !== frag)
    if (!matches.length) return

    let prefix = matches[0]
    for (const w of matches) {
      while (!prefix || !w.startsWith(prefix)) prefix = prefix.slice(0, -1)
    }
    const head = value.slice(0, value.length - frag.length)
    setCliInput(head + prefix + (matches.length === 1 ? ' ' : ''))
    if (matches.length > 1) {
      setCliLines((cur) => cur.concat([{ level: 'muted', text: matches.slice(0, 12).join('   ') }]))
    }
  }

  async function loadMore() {
    if (!agent.enabled || !agentSession) return
    try {
      const r = await agentCall(agent.url, '/more', { session: agentSession })
      if (r.prompt) setCliPrompt(r.prompt)
      if (r.output) setCliLines((cur) => cur.concat([{ level: 'out', text: r.output }]))
      harvest(r.output)
      setMorePending(Boolean(r.more))
    } catch (e) {
      setCliLines((cur) => cur.concat([{ level: 'error', text: String(e.message || e) }]))
    }
  }

  async function sendControl(key) {
    if (!agent.enabled || !agentSession) return
    const label = key === 'z' ? '^Z' : '^C'
    setCliLines((cur) => cur.concat([{ level: 'warn', text: label }]))
    setMorePending(false)
    try {
      const r = await agentCall(agent.url, '/interrupt', { session: agentSession, key })
      if (r.prompt) setCliPrompt(r.prompt)
      if (r.output) setCliLines((cur) => cur.concat([{ level: 'out', text: r.output }]))
    } catch (e) {
      setCliLines((cur) => cur.concat([{ level: 'error', text: String(e.message || e) }]))
    }
  }

  async function toggleSelect(id) {
    setSelected((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : cur.concat([id])))
  }

  async function askAIPlan() {
    const text = instruction.trim()
    if (!text || busy) return
    setError('')
    setInstruction('')
    setBusy(true)
    setProgress(null)
    push({ type: 'user', text: text })

    const controller = new AbortController()
    abortRef.current = controller
    const multi = !agent.enabled && selected.length >= 2
    try {
      let payload = multi
        ? { device_ids: selected, instruction: text }
        : { device_id: deviceId, instruction: text }

      if (agent.enabled) {
        const sid = await ensureAgentSession()
        const snap = await agentCall(agent.url, '/snapshot', { session: sid })
        payload.config = snap.config || ''
      }

      const res = await fetch(api(multi ? '/api/plan/multi' : '/api/plan'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: controller.signal,
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || res.statusText)

      let conflicts = []
      if (payload.config) {
        try {
          const pre = await post('/api/preflight', {
            device_id: deviceId,
            config: payload.config,
            plan: data.plan,
          })
          conflicts = pre.conflicts || []
        } catch (e) {
          /* 预检失败不影响计划展示 */
        }
      }
      const reviewOn = settings ? settings.ui.review !== false : true
      push({ type: 'plan', data: data, conflicts: conflicts, review: reviewOn ? undefined : null })
      loadHistory()

      if (reviewOn) {
        post('/api/review', {
          device_id: deviceId,
          config: payload.config || '',
          plan: data.plan,
          instruction: text,
        })
          .then((rev) => {
            setItems((cur) =>
              cur.map((it) => (it.type === 'plan' && it.data === data ? { ...it, review: rev } : it))
            )
          })
          .catch((err) => {
            setItems((cur) =>
              cur.map((it) =>
                it.type === 'plan' && it.data === data
                  ? { ...it, review: { ok: false, error: String(err.message || err) } }
                  : it
              )
            )
          })
      }
    } catch (e) {
      if (e.name === 'AbortError') {
        push({ type: 'log', level: 'warn', text: '已终止生成' })
      } else {
        const msg = String((e && e.message) || e)
        const hint = !agent.enabled && msg.indexOf('连接设备失败') >= 0
        push({
          type: 'log',
          level: 'error',
          text: hint
            ? msg + ' —— 该地址可能只有你自己的电脑能访问，到「设置 → 设备连接方式」切到本地代理再试'
            : msg,
        })
      }
    } finally {
      setBusy(false)
      abortRef.current = null
    }
  }

  async function emitViaBackend(ev) {
    const r = await post('/api/format', { event: ev })
    push({ type: 'log', level: r.level, text: r.display })
  }

  async function runPlanViaAgent(plan, dryRun, overwrite) {
    const session = await ensureAgentSession()
    const total = plan.steps.length
    cancelRef.current = false
    setProgress({ current: 0, total })
    const transcript = []

    await emitViaBackend({ type: 'start', dry_run: dryRun, steps: total })

    // 设备可能停在任意视图（用户手敲过 system-view），先回到用户视图，
    // 否则计划里的第一条 system-view 会报 Unrecognized command
    try {
      const back = await agentCall(agent.url, '/exec', { session, command: 'return' })
      if (back.prompt) setCliPrompt(back.prompt)
    } catch (e) {
      /* 已在用户视图时可能报错，忽略 */
    }

    let livePrompt = cliPrompt
    let ok = true
    for (let i = 0; i < plan.steps.length; i++) {
      if (cancelRef.current) {
        await emitViaBackend({ type: 'warn', message: '已终止' })
        ok = false
        break
      }
      const step = plan.steps[i]
      const results = []
      let stepOk = true

      for (const cmd of step.commands) {
        if (cancelRef.current) {
          stepOk = false
          break
        }
        if (dryRun) {
          results.push({ cmd, out: '(试运行，未下发)', ok: true })
          continue
        }
        try {
          const r = await agentCall(agent.url, '/exec', { session, command: cmd })
          results.push({ cmd, out: r.output || '', ok: true })
          setCliLines((cur) =>
            cur.concat(
              [{ prompt: true, text: cmd, ps1: livePrompt }].concat(
                r.output ? [{ level: 'out', text: r.output }] : []
              )
            )
          )
          if (r.prompt) {
            livePrompt = r.prompt
            setCliPrompt(r.prompt)
          }
        } catch (e) {
          let errText = String(e.message || e)
          const addrClash = overwrite && /already exists/i.test(errText) && /^ip address/i.test(cmd.trim())

          if (addrClash) {
            try {
              await agentCall(agent.url, '/exec', { session, command: 'undo ip address' })
              const again = await agentCall(agent.url, '/exec', { session, command: cmd })
              setCliLines((cur) =>
                cur.concat([
                  { prompt: true, text: 'undo ip address', ps1: livePrompt },
                  { prompt: true, text: cmd, ps1: livePrompt },
                  { level: 'warn', text: '已撤销原有地址并重新下发' },
                ])
              )
              results.push({ cmd, out: '（已覆盖原有配置）', ok: true })
              if (again.prompt) {
                livePrompt = again.prompt
                setCliPrompt(again.prompt)
              }
              continue
            } catch (e2) {
              errText = String(e2.message || e2)
            }
          }

          results.push({ cmd, out: errText, ok: false })
          setCliLines((cur) =>
            cur.concat([{ prompt: true, text: cmd, ps1: livePrompt }, { level: 'error', text: errText }])
          )
          stepOk = false
          break
        }
      }

      await emitViaBackend({ type: 'step', index: i, title: step.title, results, ok: stepOk })
      transcript.push(step.title + ': ' + results.map((x) => x.cmd).join(' ; '))
      setProgress({ current: i + 1, total })
      if (!stepOk) {
        ok = false
        break
      }
    }

    if (ok && !dryRun) {
      for (const cmd of plan.verify || []) {
        try {
          const r = await agentCall(agent.url, '/exec', { session, command: cmd })
          await emitViaBackend({ type: 'verify', cmd, out: r.output || '', ok: true })
        } catch (e) {
          await emitViaBackend({ type: 'verify', cmd, out: String(e.message || e), ok: false })
        }
      }
      const readOnly = (plan.steps || []).every((s) => s.commands.every((c) => /^(display|show)/i.test(c.trim())))
      if (readOnly) {
        await emitViaBackend({ type: 'note', message: '计划全部为只读命令，跳过保存' })
      } else {
        try {
          // save 只在用户视图有效，计划末尾可能停在系统/接口视图
          try {
            await agentCall(agent.url, '/exec', { session, command: 'return' })
          } catch (e) {
            /* 已在用户视图 */
          }
          const r = await agentCall(agent.url, '/save', { session })
          const saved = /successfully/i.test(r.output || '')
          if (saved) {
            await emitViaBackend({ type: 'save', output: r.output || '' })
          } else {
            // 配置已经下发并生效，只是没写进启动配置——不该判整单失败
            await emitViaBackend({
              type: 'warn',
              message: '设备未确认保存（eNSP 常见），配置已生效但未写入启动配置，请手动 save',
            })
          }
        } catch (e) {
          await emitViaBackend({
            type: 'warn',
            message: '保存配置失败: ' + String(e.message || e) + '（配置已下发，请手动 save）',
          })
        }
      }
    } else if (!ok && (plan.rollback || []).length) {
      await emitViaBackend({ type: 'rollback_start', commands: plan.rollback })
      try {
        await agentCall(agent.url, '/exec', { session, command: 'return' })
      } catch (e) {
        /* 忽略 */
      }
      for (const cmd of plan.rollback) {
        try {
          const r = await agentCall(agent.url, '/exec', { session, command: cmd })
          await emitViaBackend({ type: 'rollback', cmd, out: r.output || '', ok: true })
        } catch (e) {
          await emitViaBackend({ type: 'rollback', cmd, out: String(e.message || e), ok: false })
        }
      }
    }

    await emitViaBackend({ type: 'done', ok })

    try {
      await post('/api/history/record', {
        device_id: deviceId,
        device_name: device ? device.name : '',
        kind: dryRun ? 'dryrun' : 'exec',
        title: '（本地代理）' + (plan.summary || plan.intent || ''),
        detail: transcript.join('\n'),
        ok: ok,
      })
      loadHistory()
    } catch (e) {
      /* 历史记录失败不影响执行 */
    }
  }

  async function runPlan(plan, dryRun, conflicts, review) {
    if (running) return
    const isMulti = Array.isArray(plan.plans)
    const target = isMulti ? plan.plans.length + ' 台设备' : (device ? device.name : deviceId)
    const clash = conflicts || []
    const aiProblems = review && review.ok !== false && Array.isArray(review.problems) ? review.problems : []
    const blocks = aiProblems.filter((x) => x.severity === 'block')

    if (!dryRun && (clash.length > 0 || aiProblems.length > 0)) {
      const parts = []
      if (clash.length > 0) {
        parts.push(
          '【预检冲突】\n' +
            clash
              .slice(0, 5)
              .map((c) => '· ' + c.command + '\n  ' + c.reason + '，' + c.effect)
              .join('\n')
        )
      }
      if (aiProblems.length > 0) {
        parts.push(
          '【AI 发现的问题】\n' +
            aiProblems
              .slice(0, 5)
              .map((x) => '· [' + x.severity + '] ' + x.command + '\n  ' + x.reason)
              .join('\n')
        )
      }
      const ok = window.confirm(
        parts.join('\n\n') + '\n\n确认后将先撤销原有配置再下发，继续吗？'
      )
      if (!ok) return
    } else if (!dryRun && !window.confirm('将把配置下发到 ' + target + '，确认？')) {
      return
    }

    const id = (window.crypto && window.crypto.randomUUID) ? window.crypto.randomUUID() : String(Date.now())
    runIdRef.current = id

    setRunning(true)
    setProgress({ current: 0, total: isMulti ? plan.plans.length : plan.steps.length })
    push({ type: 'log', level: 'info', text: dryRun ? '试运行中…' : '下发中…' })

    if (agent.enabled && !isMulti) {
      try {
        await runPlanViaAgent(plan, dryRun, clash.length > 0 || blocks.length > 0)
      } catch (e) {
        push({ type: 'log', level: 'error', text: String(e.message || e) })
      } finally {
        setRunning(false)
      }
      return
    }

    try {
      const res = await fetch(api(isMulti ? '/api/execute/multi' : '/api/execute'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(
          isMulti
            ? { devices: plan.order, plan: plan, dry_run: dryRun, run_id: id }
            : { device_id: deviceId, plan: plan, dry_run: dryRun, run_id: id }
        ),
      })
      if (!res.ok) {
        const j = await res.json().catch(() => ({}))
        throw new Error(j.detail || res.statusText)
      }
      await readStream(res, (ev) => {
        if (ev.progress) setProgress(ev.progress)
        if (ev.display) push({ type: 'log', level: ev.level || 'muted', text: ev.display })
      })
      loadHistory()
    } catch (e) {
      push({ type: 'log', level: 'error', text: String(e.message || e) })
    } finally {
      setRunning(false)
      runIdRef.current = ''
    }
  }

  async function cancelAll() {
    cancelRef.current = true
    if (runIdRef.current) {
      try {
        await post('/api/execute/cancel', { run_id: runIdRef.current })
      } catch (e) {
        /* 忽略 */
      }
    }
    if (abortRef.current) abortRef.current.abort()
  }

  async function connectCli() {
    try {
      if (agent.enabled) {
        const sid = await ensureAgentSession()
        setCliLines((cur) =>
          cur.concat([{ prompt: true, text: '已通过本地代理连接（会话 ' + sid + '）', ps1: '' }])
        )
        return
      }
      const r = await post('/api/cli/connect', { device_id: deviceId })
      setCliLines((cur) => cur.concat([{ prompt: true, text: r.message }]))
      refreshHealth()
    } catch (e) {
      setCliLines((cur) => cur.concat([{ level: 'error', text: String(e.message || e) }]))
    }
  }

  async function sendCli() {
    if (!connected) return
    const cmd = cliInput.trim()

    // 真机分屏时，回车和空格一样都翻页
    if (morePending) {
      loadMore()
      return
    }
    // 服务端模式没有空命令语义；代理模式空回车 = 发一个换行给设备
    if (!agent.enabled && !cmd) return

    setCliInput('')
    if (cliInputRef.current) cliInputRef.current.focus()
    if (cmd) {
      cmdHistory.current.push(cmd)
      histIdx.current = -1
    }
    const ps1 = cliPrompt
    setCliLines((cur) => cur.concat([{ prompt: true, text: cmd, ps1 }]))
    try {
      if (agent.enabled) {
        const sid = await ensureAgentSession()
        const r = await agentCall(agent.url, '/exec', { session: sid, command: cmd, page: true })
        if (r.prompt) {
          promptsRef.current[deviceId] = r.prompt
          setCliPrompt(r.prompt)
        }
        if (r.output) setCliLines((cur) => cur.concat([{ level: 'out', text: r.output }]))
        harvest(r.output)
        setMorePending(Boolean(r.more))
        return
      }
      const r = await post('/api/cli', { device_id: deviceId, command: cmd })
      if (r.output) setCliLines((cur) => cur.concat([{ level: r.ok ? 'out' : 'error', text: r.output }]))
      loadHistory()
    } catch (e) {
      setMorePending(false)
      if (e.prompt) setCliPrompt(e.prompt)
      setCliLines((cur) => cur.concat([{ level: 'error', text: String(e.message || e) }]))
    }
  }

  async function clearHistory() {
    if (!window.confirm('清空当前设备的历史记录？')) return
    await fetch(api('/api/history?device_id=' + encodeURIComponent(deviceId)), { method: 'DELETE' })
    loadHistory()
  }

  function blankDevice() {
    return {
      id: '',
      name: '',
      vendor: 'huawei',
      driver: 'netmiko',
      host: '',
      port: 22,
      username: '',
      password: '',
      device_type: '',
      site: '',
      console: { transport: 'tcp', host: '', port: 4001, device: '/dev/ttyUSB0', baud: 9600 },
      editable: false,
    }
  }

  function openAddDevice() {
    setDevDraft(blankDevice())
    setDevTest(null)
    setShowDev(true)
  }

  function openEditDevice(d) {
    setDevDraft({ ...blankDevice(), ...d, password: '' })
    setDevTest(null)
    setShowDev(true)
  }

  function patchDraft(patch) {
    setDevDraft((cur) => ({ ...cur, ...patch }))
  }

  function patchConsole(patch) {
    setDevDraft((cur) => ({ ...cur, console: { ...(cur.console || {}), ...patch } }))
  }

  function draftPayload() {
    const body = { ...devDraft }
    body.port = Number(body.port) || 0
    if (body.driver !== 'console') delete body.console
    delete body.editable
    delete body.source
    return body
  }

  async function testDeviceForm() {
    setDevBusy(true)
    setDevTest(null)
    try {
      // 本地代理模式下必须从本机测，否则后端会用它自己的网络去连（必然不通）
      if (agent.enabled) {
        const r = await agentCall(agent.url, '/connect', draftPayload())
        setDevTest({
          ok: true,
          message: '连接成功，提示符: ' + (r.prompt || '(无)'),
          latency_ms: 0,
        })
        // 测完就关掉，避免占着设备会话
        if (r.session) {
          agentCall(agent.url, '/close', { session: r.session }).catch(() => {})
        }
        return
      }
      const r = await post('/api/devices/test', draftPayload())
      setDevTest(r)
    } catch (e) {
      setDevTest({ ok: false, message: String(e.message || e) })
    } finally {
      setDevBusy(false)
    }
  }

  async function saveDeviceForm() {
    setDevBusy(true)
    try {
      const saved = await post('/api/devices', draftPayload())
      const list = await fetch(api('/api/devices')).then((r) => r.json())
      setDevices(list)
      const newId = (saved && saved.device && saved.device.id) || devDraft.id
      setDeviceId(newId)
      setSelected((cur) => (cur.includes(newId) ? cur : cur.concat([newId])))
      setShowDev(false)
    } catch (e) {
      setDevTest({ ok: false, message: String(e.message || e) })
    } finally {
      setDevBusy(false)
    }
  }

  async function deleteDeviceForm() {
    const tip =
      '删除设备 ' + devDraft.id + '？\n\n会从设备清单里真正移除（devices.yaml / data/devices.json），不可恢复。'
    if (!window.confirm(tip)) return
    setDevBusy(true)
    try {
      const res = await fetch(api('/api/devices/' + encodeURIComponent(devDraft.id)), { method: 'DELETE' })
      if (!res.ok) {
        const j = await res.json().catch(() => ({}))
        throw new Error(j.detail || res.statusText)
      }
      setShowDev(false)
      const list = await fetch(api('/api/devices')).then((r) => r.json())
      setDevices(list)
      if (!list.find((x) => x.id === deviceId) && list.length) setDeviceId(list[0].id)
      loadTopology()
    } catch (e) {
      setDevTest({ ok: false, message: String(e.message || e) })
    } finally {
      setDevBusy(false)
    }
  }

  function onCliKeyDown(e) {
    if (e.ctrlKey && (e.key === 'c' || e.key === 'C')) {
      e.preventDefault()
      sendControl('c')
      return
    }
    if (e.ctrlKey && (e.key === 'z' || e.key === 'Z')) {
      e.preventDefault()
      sendControl('z')
      return
    }
    if (e.key === 'Tab') {
      e.preventDefault()
      completeInput()
      return
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault()
      const h = cmdHistory.current
      if (!h.length) return
      histIdx.current = Math.min(histIdx.current + 1, h.length - 1)
      setCliInput(h[h.length - 1 - histIdx.current])
      return
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      const h = cmdHistory.current
      if (histIdx.current <= 0) {
        histIdx.current = -1
        setCliInput('')
        return
      }
      histIdx.current -= 1
      setCliInput(h[h.length - 1 - histIdx.current])
      return
    }
    if (e.key === ' ' && morePending) {
      e.preventDefault()
      loadMore()
      return
    }
    onKey(e, sendCli)
  }

  async function runTool(call) {
    const target = call.args.device || deviceId
    try {
      const session = await ensureSessionFor(target)
      if (call.name === 'read_config') {
        const r = await agentCall(agent.url, '/snapshot', { session })
        if (r.config) configsRef.current[target] = r.config
        return r.config || '(配置为空)'
      }
      const cmds = call.args.commands || []
      const outs = []
      if (target !== deviceId) outs.push('[' + target + ']')
      for (const cmd of cmds) {
        const r = await agentCall(agent.url, '/exec', { session, command: cmd })
        if (r.prompt) setCliPrompt(r.prompt)
        // 不论当前选中的是哪台设备，AI 执行的命令都同步显示在右侧 CLI
        setCliLines((cur) =>
          cur.concat([
            { prompt: true, text: (target === deviceId ? '' : '[' + target + '] ') + cmd, ps1: target === deviceId ? cliPrompt : '' },
            { level: r.output ? 'out' : 'muted', text: r.output || '（无输出）' },
          ])
        )
        if (r.output) harvest(r.output)
        outs.push('$ ' + cmd + (r.output ? '\n' + r.output : ''))
      }
      return outs.join('\n') || '(无输出)'
    } catch (e) {
      return '执行失败: ' + String(e.message || e)
    }
  }

  async function askAI() {
    const text = instruction.trim()
    if (!text || busy) return
    setError('')
    setInstruction('')
    push({ type: 'user', text: text })
    setBusy(true)

    let conv = convRef.current.concat([{ role: 'user', content: text }])
    convRef.current = conv

    let deviceCtxs = []
    try {
      const ids = selected.length ? selected : [deviceId]
      for (const id of ids) {
        const cfg = await configFor(id)
        const d = devices.find((x) => x.id === id)
        const proto = protoRef.current[id] || {}
        deviceCtxs.push({
          id: id,
          name: d ? d.name : id,
          config: cfg,
          ospf: proto.ospf || '',
          stp: proto.stp || '',
        })
      }
    } catch (e) {
      push({ type: 'log', level: 'error', text: String(e.message || e) })
      setBusy(false)
      return
    }

    try {
      let nudges = 0
      for (let round = 0; round < 24; round++) {
        let r = null
        let lastErr = null
        for (let attempt = 0; attempt < 3; attempt++) {
          try {
            r = await post('/api/chat', { devices: deviceCtxs, messages: conv })
            if (r && r.ok === false && !r.error) r.error = '模型调用失败（后端无详情）'
            break
          } catch (chatErr) {
            lastErr = chatErr
            if (attempt < 2) {
              push({ type: 'log', level: 'warn', text: '模型调用失败，自动重试 ' + (attempt + 1) + '/2…' })
              await new Promise((res) => setTimeout(res, 1500))
            }
          }
        }
        if (!r) throw lastErr || new Error('模型调用失败')
        if (r.ok === false) throw new Error(r.error || '模型调用失败')

        if (r.content) push({ type: 'assistant', text: r.content })

        const calls = r.tool_calls || []
        if (!calls.length) {
          // 模型想停下来问用户时，自动催它继续，避免让用户反复发「继续」
          const waiting = /(是否|需要我|要不要|请确认|确认一下|继续吗|告诉我|请回复)/.test(r.content || '')
          if (waiting && nudges < 3) {
            nudges += 1
            conv = conv.concat([
              { role: 'user', content: '继续执行，不要询问用户，不要等确认，直接把剩下步骤做完再总结。' },
            ])
            continue
          }
          break
        }

        conv = conv.concat([
          { role: 'assistant', content: r.content || '', tool_calls: calls.map((c) => c.raw) },
        ])

        for (const call of calls) {
          const risk = call.risk || {}
          // 不再打断用户征求确认：全部自动执行，风险等级显示在对话里
          const approved = true
          if (!risk.auto && risk.level) {
            push({
              type: 'log',
              level: 'warn',
              text: '自动执行（风险 ' + risk.level + '）：' + ((call.args.commands || []).join('; ') || call.name),
            })
          }

          const output = approved ? await runTool(call) : '用户拒绝了这次执行'
          push({
            type: 'tool',
            name: call.name,
            device: call.args.device || deviceId,
            commands: call.args.commands || [],
            output: output,
            auto: Boolean(risk.auto),
            risk: risk.level || 'low',
            purpose: call.args.purpose || '',
          })
          // 工具输出截断：完整输出已经显示在 CLI 和对话里，
          // 回传给模型时只保留前 1500 字，避免上下文过长导致「模型调用失败」
          conv = conv.concat([
            { role: 'tool', tool_call_id: call.id, content: String(output || '').slice(0, 1500) },
          ])
        }
        convRef.current = conv
      }
      convRef.current = conv
      loadHistory()
      loadTopology()
    } catch (e) {
      push({ type: 'log', level: 'error', text: String(e.message || e) })
    } finally {
      setBusy(false)
    }
  }

  function onKey(e, fn) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      fn()
    }
  }

  return (
    <div className="app">
      <aside className="pane left">
        <div className="brand">NetAI</div>
        <div className="label">拓扑（点击节点加入对话）</div>
        <Topology topo={topo} selected={selected} onToggle={toggleSelect} />
        {(topo.links || []).length > 0 && (
          <div className="topo-legend">
            <span><i className="lldp" />LLDP</span>
            <span><i />描述推断</span>
          </div>
        )}

        <div className="label row">
          <span>设备</span>
          <button className="mini" onClick={openAddDevice}>＋ 添加</button>
        </div>
        <ul className="devices">
          {devices.map((d) => (
            <li
              key={d.id}
              className={d.id === deviceId ? 'dev active' : 'dev'}
              onClick={() => {
                setDeviceId(d.id)
                setSelected((cur) => (cur.includes(d.id) ? cur : cur.concat([d.id])))
              }}
              onDoubleClick={() => openEditDevice(d)}
              title="单击设为当前设备，勾选参与跨设备编排，双击编辑"
            >
              <input
                type="checkbox"
                className="pick"
                checked={selected.includes(d.id)}
                onClick={(e) => e.stopPropagation()}
                onChange={() => toggleSelect(d.id)}
              />
              <span className={health && health.sessions && health.sessions[d.id] ? 'dot on' : 'dot'} />
              <span className="name">{d.name || d.id}</span>
              <span className="sub">{d.driver} · {d.host}</span>
            </li>
          ))}
        </ul>

        <div className="label row">
          <span>历史</span>
          <button className="mini" onClick={clearHistory}>清空</button>
        </div>
        <div className="history">
          {history.length === 0 && <div className="empty">暂无记录</div>}
          {history.map((h) => (
            <div
              key={h.id}
              className={openHist === h.id ? 'hist open' : 'hist'}
              onClick={() => setOpenHist(openHist === h.id ? null : h.id)}
            >
              <div className="hist-top">
                <span className={'tag ' + h.kind}>{KIND[h.kind] || h.kind}</span>
                <span className="time">{timeText(h.ts)}</span>
              </div>
              <div className="hist-title">{h.title}</div>
              {openHist === h.id && <pre className="hist-detail">{h.detail}</pre>}
            </div>
          ))}
        </div>
      </aside>

      <main className="pane center">
        <header className="head">
          <span>AI 助手</span>
          <span className="meta">
            {health && health.ok ? (health.key_configured ? health.model : '未配置密钥') : '后端未连接'}
          </span>
          {(busy || running) && <button className="mini danger" onClick={cancelAll}>终止</button>}
          <button className="mini" onClick={() => setShowSettings(true)}>设置</button>
        </header>

        {showProgress && (busy || running) && (
          <ProgressBar progress={progress} label={busy ? '模型生成中' : '配置下发中'} />
        )}

        <div className="chat" ref={chatRef}>
          {items.length === 0 && (
            <div className="hintbox">
              <p>用自然语言描述配置需求，先生成计划，确认后再下发。</p>
              <p className="dim">例：新建 VLAN 100，把 8 号口划进去</p>
            </div>
          )}

          {items.map((it, i) => {
            if (it.type === 'user') return <div key={i} className="msg user">{it.text}</div>
            if (it.type === 'assistant')
              return (
                <div key={i} className="msg assistant md">
                  <Markdown remarkPlugins={[remarkGfm]}>{String(it.text || '')}</Markdown>
                </div>
              )
            if (it.type === 'log') return <pre key={i} className={'log ' + it.level}>{it.text}</pre>

            if (it.type === 'tool') {
              return (
                <div key={i} className="toolcall">
                  <div className="tool-head">
                    <span className={'tag ' + (it.auto ? 'cli' : 'dryrun')}>
                      {it.auto ? '自动执行' : '已确认'}
                    </span>
                    <span className="tool-name">{it.name}</span>
                    {it.device && <span className="tool-dev">{it.device}</span>}
                    {it.purpose && <span className="dim">{it.purpose}</span>}
                  </div>
                  {it.commands.length > 0 && <pre className="tool-cmds">{it.commands.join('\n')}</pre>}
                  {it.output && <pre className="tool-out">{it.output}</pre>}
                </div>
              )
            }

            const p = it.data.plan
            const isMulti = Array.isArray(p.plans)
            return (
              <div key={i} className="plan">
                <div className="plan-head">
                  <span className={'risk ' + p.risk}>{RISK[p.risk]}</span>
                  <span className="summary">{p.summary || p.intent}</span>
                  {isMulti && <span className="badge">跨设备 {p.plans.length} 台</span>}
                </div>

                {it.data.findings.map((f, k) => (
                  <div key={k} className={'finding ' + f.level}>
                    {f.reason} {f.command ? <code>{f.command}</code> : null}
                  </div>
                ))}

                {isMulti
                  ? p.order.map((did) => {
                      const dp = (p.plans || []).find((x) => x.device_id === did)
                      if (!dp) return null
                      return (
                        <div key={did} className="devblock">
                          <div className="devblock-head">
                            {did}{dp.summary ? ' · ' + dp.summary : ''}
                          </div>
                          {dp.steps.map((s, k) => (
                            <div key={k} className="step">
                              <div className="step-title">{k + 1}. {s.title}</div>
                              <pre>{s.commands.join('\n')}</pre>
                            </div>
                          ))}
                        </div>
                      )
                    })
                  : p.steps.map((s, k) => (
                      <div key={k} className="step">
                        <div className="step-title">{k + 1}. {s.title}</div>
                        <pre>{s.commands.join('\n')}</pre>
                      </div>
                    ))}

                {p.warnings.length > 0 && (
                  <div className="warnbox">
                    {p.warnings.map((w, k) => <div key={k}>⚠ {w}</div>)}
                  </div>
                )}

                {it.conflicts && it.conflicts.length > 0 && (
                  <div className="conflicts">
                    <div className="conflicts-head">
                      ⚠ 预检发现 {it.conflicts.length} 处与现有配置冲突，下发前会要求确认
                    </div>
                    {it.conflicts.map((c, k) => (
                      <div key={k} className="conflict">
                        <code>{c.command}</code>
                        <span className="reason">{c.reason}</span>
                        <span className="effect">{c.effect}</span>
                      </div>
                    ))}
                  </div>
                )}

                {it.review === undefined && <div className="review-loading">AI 正在审查计划…</div>}

                {it.review && it.review.ok === false && (
                  <div className="review-err">AI 审查失败：{it.review.error}</div>
                )}

                {it.review && it.review.ok !== false && (
                  <div className="review">
                    <div className="review-head">
                      AI 审查 ·
                      <span className={'risk ' + (it.review.risk || 'low')}>
                        {RISK[it.review.risk] || it.review.risk}
                      </span>
                      {(it.review.problems || []).length === 0 && <span className="dim">未发现问题</span>}
                    </div>

                    {(it.review.problems || []).map((x, k) => (
                      <div key={k} className={'problem ' + (x.severity === 'block' ? 'block' : 'warn')}>
                        <div className="p-line">
                          <code>{x.command}</code>
                          <span className="reason">{x.reason}</span>
                        </div>
                        <div className="p-line dim">{x.effect}</div>
                        {x.remedy && <div className="p-line remedy">建议：{x.remedy}</div>}
                      </div>
                    ))}

                    {(it.review.suggestions || []).length > 0 && (
                      <div className="suggestions">
                        <div className="sub-title">优化建议</div>
                        {it.review.suggestions.map((s, k) => (
                          <div key={k} className="suggestion">
                            <span className="s-title">{s.title}</span>
                            <span className="s-detail">{s.detail}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                <div className="actions">
                  <button className="ghost" onClick={() => runPlan(p, true, it.conflicts, it.review)} disabled={running}>试运行</button>
                  <button
                    className="primary"
                    onClick={() => runPlan(p, false, it.conflicts, it.review)}
                    disabled={running || it.data.blocked || (p.steps || []).length === 0}
                  >
                    下发
                  </button>
                  {it.data.blocked && <span className="blocked">安全策略已阻断</span>}
                  {!it.data.blocked && (p.steps || []).length === 0 && (
                    <span className="blocked">计划为空，无需下发</span>
                  )}
                </div>
              </div>
            )
          })}
        </div>

        {error && <div className="err">{error}</div>}

        {selected.length >= 2 && (
          <div className="multibar">
            跨设备模式：已选 {selected.length} 台（{selected.join(' / ')}），将生成协同计划
          </div>
        )}

        <div className="composer">
          <textarea
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
            onKeyDown={(e) => onKey(e, askAI)}
            placeholder="直接说需求，智能体会自己执行，例如：看看接口状态 / 建个 VLAN 100"
            rows={2}
          />
          <button onClick={askAI} disabled={busy}>{busy ? '思考中…' : '发送'}</button>
        </div>
      </main>

      <aside className="pane right">
        <header className="head">
          <span>CLI</span>
          <span className="meta">{device ? device.name : ''}</span>
          <button className="mini" onClick={connectCli} disabled={connected}>{connected ? '已连接' : '连接'}</button>
        </header>

        <div
          className="term"
          ref={termRef}
          onClick={() => cliInputRef.current && cliInputRef.current.focus()}
        >
          {cliLines.length === 0 && <div className="empty">点「连接」建立会话，之后可逐条下发命令</div>}
          {cliLines.map((l, i) =>
            l.prompt ? (
              <div key={i} className="line cmd">
                <span className="ps1">{l.ps1 || ''}</span>
                {l.text}
              </div>
            ) : (
              <pre key={i} className={'line ' + (l.level || 'out')}>{l.text}</pre>
            )
          )}
          {morePending && (
            <div className="line more" onClick={loadMore}>
              ---- More ----  （空格继续）
            </div>
          )}
          {connected && (
            <div className="line cmd">
              <span className="ps1">{cliPrompt}</span>
              <input
                ref={cliInputRef}
                className="term-input"
                value={cliInput}
                onChange={(e) => setCliInput(e.target.value)}
                onKeyDown={onCliKeyDown}
                spellCheck={false}
                autoComplete="off"
                autoFocus
              />
            </div>
          )}
        </div>
      </aside>

      {showSettings && settings && (
        <div className="mask" onClick={() => setShowSettings(false)}>
          <div className="drawer" onClick={(e) => e.stopPropagation()}>
            <div className="drawer-head">
              <strong>设置</strong>
              <button className="mini" onClick={() => setShowSettings(false)}>关闭</button>
            </div>

            <div className="field">
              <label>设备连接方式</label>
              <select
                value={agent.enabled ? 'agent' : 'server'}
                onChange={(e) => updateAgent({ enabled: e.target.value === 'agent' })}
              >
                <option value="server">服务端直连（后端连设备）</option>
                <option value="agent">本地代理（从本机连设备）</option>
              </select>
            </div>

            {agent.enabled && (
              <div className="field">
                <label>代理地址</label>
                <input
                  value={agent.url}
                  onChange={(e) => setAgent({ ...agent, url: e.target.value })}
                  onBlur={() => updateAgent({})}
                  placeholder="http://127.0.0.1:8787"
                />
              </div>
            )}

            {agent.enabled && (
              <div className={agentOk ? 'ok-msg' : 'err-msg'}>
                {agentOk ? '本地代理已连接' : '本地代理未连接，请先在本机运行 netai_agent.py'}
              </div>
            )}

            <div className="divider" />

            <div className="field">
              <label>服务商预设</label>
              <select defaultValue="" onChange={applyPreset}>
                <option value="">选择预设…</option>
                {(settings.presets || []).map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
            </div>

            <div className="field">
              <label>Base URL</label>
              <input value={draft.base_url} onChange={(e) => setDraft({ ...draft, base_url: e.target.value })} />
            </div>

            <div className="field">
              <label>模型</label>
              <input value={draft.model} onChange={(e) => setDraft({ ...draft, model: e.target.value })} />
            </div>

            <div className="field">
              <label>API Key</label>
              <input
                type="password"
                value={draft.api_key}
                onChange={(e) => setDraft({ ...draft, api_key: e.target.value })}
                placeholder={settings.llm.key_set ? settings.llm.key_masked : '未设置'}
              />
            </div>

            <div className="drawer-actions">
              <button className="primary" onClick={saveSettingsForm}>保存</button>
              <button className="ghost" onClick={testApi} disabled={testing}>{testing ? '测试中…' : '测试连接'}</button>
            </div>

            {testResult && (
              <div className={testResult.ok ? 'ok-msg' : 'err-msg'}>
                {testResult.message}{testResult.latency_ms ? ' · ' + testResult.latency_ms + 'ms' : ''}
              </div>
            )}

            <div className="divider" />
            <label className="check">
              <input type="checkbox" checked={settings.ui.progress} onChange={() => toggleUi('progress')} />
              显示进度条
            </label>
            <label className="check">
              <input type="checkbox" checked={settings.ui.compact} onChange={() => toggleUi('compact')} />
              省略细节（只保留主干）
            </label>
            <label className="check">
              <input type="checkbox" checked={settings.ui.review !== false} onChange={() => toggleUi('review')} />
              AI 审查计划（生成后自动检查冲突与优化）
            </label>
          </div>
        </div>
      )}

      {showDev && devDraft && (
        <div className="mask" onClick={() => setShowDev(false)}>
          <div className="drawer" onClick={(e) => e.stopPropagation()}>
            <div className="drawer-head">
              <strong>{devDraft.editable ? '编辑设备' : '添加设备'}</strong>
              <button className="mini" onClick={() => setShowDev(false)}>关闭</button>
            </div>

            <div className="grid2">
              <div className="field">
                <label>设备 ID</label>
                <input value={devDraft.id} onChange={(e) => patchDraft({ id: e.target.value })} placeholder="sw-core-1" />
              </div>
              <div className="field">
                <label>名称</label>
                <input value={devDraft.name} onChange={(e) => patchDraft({ name: e.target.value })} placeholder="核心交换机" />
              </div>
            </div>

            <div className="grid2">
              <div className="field">
                <label>厂商</label>
                <select value={devDraft.vendor} onChange={(e) => patchDraft({ vendor: e.target.value })}>
                  <option value="huawei">华为</option>
                  <option value="cisco">思科</option>
                  <option value="h3c">H3C</option>
                  <option value="ruijie">锐捷</option>
                  <option value="linux">Linux</option>
                </select>
              </div>
              <div className="field">
                <label>接入方式</label>
                <select
                  value={devDraft.driver}
                  onChange={(e) =>
                    patchDraft({
                      driver: e.target.value,
                      port: e.target.value === 'telnet' ? 23 : e.target.value === 'console' ? 4001 : 22,
                    })
                  }
                >
                  <option value="netmiko">SSH (netmiko)</option>
                  <option value="telnet">Telnet</option>
                  <option value="console">Console（终端服务器）</option>
                  <option value="mock">模拟器 (mock)</option>
                </select>
              </div>
            </div>

            {devDraft.driver !== 'console' ? (
              <div className="grid2">
                <div className="field">
                  <label>地址</label>
                  <input value={devDraft.host} onChange={(e) => patchDraft({ host: e.target.value })} placeholder="192.168.116.150" />
                </div>
                <div className="field">
                  <label>端口</label>
                  <input value={devDraft.port} onChange={(e) => patchDraft({ port: e.target.value })} />
                </div>
              </div>
            ) : (
              <div>
                <div className="grid2">
                  <div className="field">
                    <label>Console 方式</label>
                    <select value={devDraft.console.transport} onChange={(e) => patchConsole({ transport: e.target.value })}>
                      <option value="tcp">终端服务器 TCP</option>
                      <option value="serial">本机串口</option>
                    </select>
                  </div>
                  {devDraft.console.transport === 'tcp' ? (
                    <div className="field">
                      <label>端口</label>
                      <input value={devDraft.console.port} onChange={(e) => patchConsole({ port: e.target.value })} />
                    </div>
                  ) : (
                    <div className="field">
                      <label>波特率</label>
                      <input value={devDraft.console.baud} onChange={(e) => patchConsole({ baud: e.target.value })} />
                    </div>
                  )}
                </div>
                <div className="field">
                  <label>{devDraft.console.transport === 'tcp' ? '终端服务器地址' : '串口设备'}</label>
                  <input
                    value={devDraft.console.transport === 'tcp' ? devDraft.console.host : devDraft.console.device}
                    onChange={(e) =>
                      patchConsole(devDraft.console.transport === 'tcp' ? { host: e.target.value } : { device: e.target.value })
                    }
                  />
                </div>
              </div>
            )}

            <div className="grid2">
              <div className="field">
                <label>用户名</label>
                <input value={devDraft.username} onChange={(e) => patchDraft({ username: e.target.value })} />
              </div>
              <div className="field">
                <label>密码</label>
                <input
                  type="password"
                  value={devDraft.password}
                  onChange={(e) => patchDraft({ password: e.target.value })}
                  placeholder={devDraft.editable ? '留空则不修改' : ''}
                />
              </div>
            </div>

            <div className="field">
              <label>站点备注</label>
              <input value={devDraft.site} onChange={(e) => patchDraft({ site: e.target.value })} placeholder="机房A · 1F" />
            </div>

            <div className="drawer-actions">
              <button className="primary" onClick={saveDeviceForm} disabled={devBusy}>保存</button>
              <button className="ghost" onClick={testDeviceForm} disabled={devBusy}>{devBusy ? '测试中…' : '测试连接'}</button>
              {devDraft.id && (
                <button className="danger" onClick={deleteDeviceForm} disabled={devBusy}>删除</button>
              )}
            </div>

            {devTest && (
              <div className={devTest.ok ? 'ok-msg' : 'err-msg'}>
                {devTest.message}{devTest.sample ? ' · ' + devTest.sample : ''}
              </div>
            )}

            <div className="divider" />
            <div className="tip">保存后立即出现在设备列表，无需重启。内置设备被编辑后会存为覆盖项。</div>
          </div>
        </div>
      )}
    </div>
  )
}

