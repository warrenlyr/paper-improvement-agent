import { useEffect, useRef, useState } from 'react'
import { getCommand, requestCommand, resolveCommand } from '../api/client'
import type { CommandResponse } from '../api/types'

const POLL_MS = 2000

export function useCommand(paperId: string, onApplied: () => void) {
  const [cmd, setCmd] = useState<CommandResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const timerRef = useRef<number | undefined>(undefined)

  useEffect(() => {
    if (cmd?.status !== 'running') return
    let cancelled = false
    const tick = async () => {
      try {
        const resp = await getCommand(paperId)
        if (cancelled) return
        setCmd(resp)
        if (resp.status === 'running') timerRef.current = window.setTimeout(tick, POLL_MS)
      } catch (err) {
        if (!cancelled) setError(String(err))
      }
    }
    timerRef.current = window.setTimeout(tick, POLL_MS)
    return () => {
      cancelled = true
      window.clearTimeout(timerRef.current)
    }
  }, [paperId, cmd?.status])

  // a fresh proposal starts with every changed block accepted
  const cmdId = cmd?.id
  const cmdStatus = cmd?.status
  useEffect(() => {
    if (cmdStatus === 'proposed' && cmd) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setSelected(new Set(cmd.diff.map((d) => d.block_id)))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cmdId, cmdStatus])

  const propose = async (text: string) => {
    if (!text) return
    setError(null)
    setBusy(true)
    try {
      setCmd(await requestCommand(paperId, text))
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  const toggle = (blockId: string) =>
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(blockId)) next.delete(blockId)
      else next.add(blockId)
      return next
    })

  const decide = async (action: 'approve' | 'reject') => {
    if (!cmd) return
    const all = cmd.diff.map((d) => d.block_id)
    const ids = all.filter((id) => selected.has(id))
    if (action === 'approve' && ids.length === 0) return
    setBusy(true)
    setError(null)
    try {
      const resp = await resolveCommand(
        paperId,
        cmd.id,
        action,
        // full selection = plain approve (backwards-compatible request shape)
        action === 'approve' && ids.length < all.length ? ids : undefined,
      )
      setCmd(resp)
      if (resp.status === 'applied') onApplied()
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  return { cmd, error, busy, selected, propose, toggle, decide }
}
