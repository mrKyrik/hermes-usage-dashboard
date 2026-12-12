/**
 * Hermes Token Kullanımı — desktop sayfasi + statusbar chip'i.
 *
 * Veri, ayni paketin Python backend'inden gelir: ctx.rest('/summary')
 *   -> /api/plugins/hermes-usage-dashboard/summary  (dashboard/plugin_api.py)
 * Backend state.db'yi salt-okunur okur; bu dosya sadece gorunumdur.
 * jsx() cagrilari ile yazilir (derlenmez), importlar SDK + react ile sinirli.
 */
import { cn, haptic, host, PALETTE_AREA, ROUTES_AREA, SIDEBAR_NAV_AREA, Tip } from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'
import { useEffect, useState } from 'react'

const ID = 'hermes-usage-dashboard'
const PATH = '/hermes-usage'
const RANGES = [
  { id: 7, label: '7g' },
  { id: 30, label: '30g' },
  { id: 90, label: '90g' },
]

function fmt(n) {
  n = Number(n) || 0
  const a = Math.abs(n)
  if (a >= 1e9) return (n / 1e9).toFixed(2) + 'B'
  if (a >= 1e6) return (n / 1e6).toFixed(2) + 'M'
  if (a >= 1e3) return (n / 1e3).toFixed(1) + 'K'
  return String(Math.round(n))
}
const full = n => (Number(n) || 0).toLocaleString('tr-TR')
const money = n => '$' + (Number(n) || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

function useSummary(rest, days) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    let alive = true
    setError(null)
    rest(`/summary?days=${days}`, { method: 'GET', timeoutMs: 20000 })
      .then(d => { if (alive) setData(d) })
      .catch(e => { if (alive) setError(e instanceof Error ? e.message : String(e)) })
    return () => { alive = false }
  }, [rest, days])
  return { data, error }
}

function Kpi({ label, value, sub }) {
  return jsxs('div', {
    className: 'rounded-lg border p-3',
    style: { borderColor: 'var(--ui-stroke-secondary)' },
    children: [
      jsx('div', { className: 'text-xs', style: { color: 'var(--ui-text-secondary)' }, children: label }),
      jsx('div', { className: 'text-xl font-semibold', children: value }),
      sub ? jsx('div', { className: 'text-xs', style: { color: 'var(--ui-text-tertiary)' }, children: sub }) : null,
    ],
  })
}

function TopList({ title, rows, labelKey, valKey, suffix }) {
  const sorted = [...(rows || [])].sort((a, b) => (b[valKey] || 0) - (a[valKey] || 0)).slice(0, 8)
  const max = Math.max(...sorted.map(r => r[valKey] || 0), 1)
  return jsxs('div', {
    className: 'rounded-lg border p-3',
    style: { borderColor: 'var(--ui-stroke-secondary)' },
    children: [
      jsx('div', { className: 'mb-2 text-sm font-medium', children: title }),
      sorted.length ? sorted.map((r, i) => jsxs('div', {
        key: i,
        children: [
          jsxs('div', {
            className: 'flex items-baseline justify-between gap-2 text-[0.8125rem]',
            children: [
              jsx('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }, children: `${i + 1}. ${r[labelKey] || '(boş)'}` }),
              jsx('span', { className: 'font-semibold', children: `${fmt(r[valKey])} ${suffix || ''}` }),
            ],
          }),
          jsx('div', {
            className: 'mb-1.5 h-1 rounded',
            style: { background: 'var(--ui-stroke-secondary)' },
            children: jsx('div', {
              className: 'h-full rounded',
              style: { width: `${((r[valKey] || 0) / max * 100).toFixed(1)}%`, background: 'var(--ui-accent)' },
            }),
          }),
        ],
      })) : jsx('div', { className: 'text-xs', style: { color: 'var(--ui-text-tertiary)' }, children: 'Veri yok' }),
    ],
  })
}

function UsagePage({ rest }) {
  const [days, setDays] = useState(30)
  const { data, error } = useSummary(rest, days)

  if (error) return jsx('div', { className: 'p-4 text-sm', children: `Veri alınamadı: ${error}` })
  if (!data) return jsx('div', { className: 'p-4 text-sm', style: { color: 'var(--ui-text-tertiary)' }, children: 'Yükleniyor…' })
  if (data.error) return jsx('div', { className: 'p-4 text-sm', children: `Hata: ${data.error}` })

  const c = data.current
  const prompt = c.inp + c.cread + c.cwrite
  const daily = (data.labels || []).map(d => {
    const b = data.breakdown[d] || {}
    return { d, tok: (b.inp || 0) + (b.outp || 0) + (b.cread || 0) + (b.cwrite || 0), req: b.req || 0 }
  })
  const dmax = Math.max(...daily.map(x => x.tok), 1)

  return jsxs('div', {
    className: 'flex h-full flex-col gap-3 overflow-y-auto p-4 text-sm',
    children: [
      jsxs('div', {
        className: 'flex items-center justify-between gap-2',
        children: [
          jsx('div', {
            children: [
              jsx('div', { className: 'text-base font-semibold', children: 'Token Kullanımı' }),
              jsx('div', { className: 'text-xs', style: { color: 'var(--ui-text-tertiary)' }, children: 'OpenRouter Activity tarzı Hermes istatistikleri (state.db)' }),
            ],
          }),
          jsx('div', {
            className: 'flex gap-1',
            children: RANGES.map(r => jsx('button', {
              key: r.id,
              type: 'button',
              className: cn('rounded-md border px-2 py-1 text-xs', days === r.id && 'font-semibold'),
              style: days === r.id
                ? { background: 'var(--ui-accent)', color: 'var(--ui-accent-foreground, #111)', borderColor: 'transparent' }
                : { borderColor: 'var(--ui-stroke-secondary)' },
              onClick: () => { haptic('tap'); setDays(r.id) },
              children: r.label,
            })),
          }),
        ],
      }),
      jsx('div', {
        className: 'grid grid-cols-2 gap-2 lg:grid-cols-3 xl:grid-cols-6',
        children: [
          jsx(Kpi, { label: 'Tahmini maliyet', value: money(c.cost) }),
          jsx(Kpi, { label: 'İstekler (API çağrısı)', value: full(c.req) }),
          jsx(Kpi, { label: 'Token hacmi', value: fmt(c.tokens), sub: `inp ${fmt(c.inp)} · out ${fmt(c.outp)}` }),
          jsx(Kpi, { label: 'Cache-hit', value: '%' + (prompt ? (c.cread / prompt * 100).toFixed(1) : '0,0'), sub: `${fmt(c.cread)} cache-read` }),
          jsx(Kpi, { label: 'Blended $/1M', value: '$' + (data.blended_per_1m || 0).toFixed(2) }),
          jsx(Kpi, { label: 'Oturumlar', value: full(c.sessions), sub: `${full(c.messages)} mesaj · ${full(c.tool_calls)} araç` }),
        ],
      }),
      jsxs('div', {
        className: 'rounded-lg border p-3',
        style: { borderColor: 'var(--ui-stroke-secondary)' },
        children: [
          jsx('div', { className: 'mb-2 text-sm font-medium', children: 'Günlük Token Hacmi' }),
          jsx('div', {
            className: 'flex h-28 items-end gap-px',
            children: daily.map((x, i) => jsx('div', {
              key: i,
              title: `${x.d}: ${fmt(x.tok)} token · ${fmt(x.req)} istek`,
              style: {
                flex: '1 1 0%', minWidth: '2px',
                height: `${Math.max(1, x.tok / dmax * 100)}%`,
                background: 'var(--ui-accent)', opacity: x.tok ? 0.85 : 0.15, borderRadius: '1px 1px 0 0',
              },
            })),
          }),
        ],
      }),
      jsx('div', {
        className: 'grid gap-2 lg:grid-cols-3',
        children: [
          jsx(TopList, { title: 'Modeller (token)', rows: data.by_model_table, labelKey: 'model', valKey: 'tokens', suffix: 'tok' }),
          jsx(TopList, { title: 'Sağlayıcılar (istek)', rows: data.by_provider, labelKey: 'provider', valKey: 'req', suffix: 'istek' }),
          jsx(TopList, { title: 'Kaynaklar (token)', rows: data.by_source, labelKey: 'source', valKey: 'tokens', suffix: 'tok' }),
        ],
      }),
      jsxs('div', {
        className: 'overflow-x-auto rounded-lg border p-3',
        style: { borderColor: 'var(--ui-stroke-secondary)' },
        children: [
          jsx('div', { className: 'mb-2 text-sm font-medium', children: 'Model Detayı' }),
          jsx('table', {
            className: 'w-full text-[0.8125rem]',
            children: [
              jsx('thead', {
                children: jsx('tr', {
                  style: { color: 'var(--ui-text-secondary)' },
                  children: ['Model', 'İstek', 'Input', 'Output', 'Cache-read', 'Toplam', 'Maliyet'].map((h, i) =>
                    jsx('th', { key: i, style: { textAlign: i ? 'right' : 'left', fontWeight: 500, padding: '4px 6px' }, children: h })),
                }),
              }),
              jsx('tbody', {
                children: (data.by_model_table || []).map((r, i) => jsx('tr', {
                  children: [
                    jsx('td', { style: { padding: '4px 6px' }, children: r.model }),
                    jsx('td', { style: { padding: '4px 6px', textAlign: 'right' }, children: full(r.req) }),
                    jsx('td', { style: { padding: '4px 6px', textAlign: 'right' }, children: fmt(r.inp) }),
                    jsx('td', { style: { padding: '4px 6px', textAlign: 'right' }, children: fmt(r.outp) }),
                    jsx('td', { style: { padding: '4px 6px', textAlign: 'right' }, children: fmt(r.cread) }),
                    jsx('td', { style: { padding: '4px 6px', textAlign: 'right', fontWeight: 600 }, children: fmt(r.tokens) }),
                    jsx('td', { style: { padding: '4px 6px', textAlign: 'right' }, children: money(r.cost) }),
                  ],
                }, i)),
              }),
            ],
          }),
        ],
      }),
      jsx('div', {
        className: 'text-xs',
        style: { color: 'var(--ui-text-tertiary)' },
        children: 'Detaylı grafikler, filtreler ve CSV için bağımsız pano: http://127.0.0.1:8777 (baslat.bat).',
      }),
    ],
  })
}

function UsageChip({ rest }) {
  const { data } = useSummary(rest, 1)
  const label = data?.current ? fmt(data.current.tokens) : '—'
  return jsx(Tip, {
    label: 'Token kullanımı (bugün) — panoyu aç',
    children: jsx('button', {
      className: cn(
        'inline-flex h-full items-center gap-1 px-1.5 text-[0.6875rem] transition-colors',
        'text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground'
      ),
      type: 'button',
      onClick: () => { haptic('tap'); host.navigate(PATH) },
      children: `tok: ${label}`,
    }),
  })
}

export default {
  id: ID,
  name: 'Token Kullanımı',
  description: 'Hermes token/istek istatistikleri: OpenRouter Activity tarzı pano (state.db, salt-okunur).',
  defaultEnabled: false,
  register(ctx) {
    ctx.register({
      id: 'page',
      area: ROUTES_AREA,
      data: { path: PATH },
      render: () => jsx(UsagePage, { rest: ctx.rest }),
    })
    ctx.register({
      id: 'nav',
      area: SIDEBAR_NAV_AREA,
      data: { path: PATH, label: 'Token Kullanımı', codicon: 'project' },
    })
    ctx.register({
      id: 'open-command',
      area: PALETTE_AREA,
      data: {
        id: `${ID}.open`,
        label: 'Token Kullanımı: Panoyu aç',
        keywords: ['token', 'usage', 'istatistik', 'kullanım', 'maliyet', 'cache', 'activity'],
        run: () => host.navigate(PATH),
      },
    })
    ctx.register({
      id: 'chip',
      area: 'statusBar.right',
      order: 210,
      render: () => jsx(UsageChip, { rest: ctx.rest }),
    })
  },
}
