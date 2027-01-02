import { api } from './platform'
import type { Person } from './model'

export type Turn = { id: string; seq: number; text: string }
export type Talk = { who: Person; turns: Turn[]; cases: Case[] }
export const sessionKey = (p: Person) => p.session || p.id

export type Status = 'proposed' | 'uncertain' | 'confirmed' | 'rejected'
export const states = {
  proposed: '模糊',
  uncertain: '模糊',
  confirmed: '确定',
  rejected: '不符合',
} as const
interface Claim {
  claim_id: string
  text: string
  claim_origin: string
  claim_status: Status
  evidence_level: string
  evidence_event_ids: string[]
  revision_event_ids?: string[]
  unsupported_assumptions?: string[]
  quarantined?: boolean
  notes?: string
  ambiguity_reason?: string
  unresolved_conflict?: boolean
  context_note?: string
}
interface Event {
  event_id: string
  sequence_no: number
  event_type: string
  actor: string
  occurred_at: string
  payload: {
    text?: string
    status?: string
    deleted?: boolean
    correction_of?: string
    data?: { text?: string }
  }
}
interface Snapshot {
  session_id: string
  consent: { accepted: boolean }
  events: Event[]
  claims: Claim[]
  topic_summaries?: Summary[]
}
type Summary = { topic: string; summary: string; source_event_ids: string[] }
export type Case = {
  id: string
  who: Person
  claim: Claim
  level: string
  origin: string
  label?: string
  guide?: boolean
  topicTitle?: string
  summary?: string
  sources: { id: string; seq: number; text: string; utterance: boolean }[]
}

// Project the platform's existing claims. Never infer a new status or a new topic.
function project(
  who: Person,
  claim: Claim,
  events: Map<string, Event>,
  obsolete: Set<string>,
  topics: Summary[],
): Case[] {
  const missing = (id: string) => !events.has(id) || events.get(id)?.payload?.deleted || obsolete.has(id)
  if (
    claim.quarantined ||
    claim.revision_event_ids?.length ||
    claim.notes?.includes('失效') ||
    !claim.evidence_event_ids.length ||
    claim.evidence_event_ids.some(missing)
  )
    return []
  const sources = claim.evidence_event_ids.map((id) => {
    const event = events.get(id)!
    const excerpt = event.payload?.text || event.payload?.data?.text
    const text = typeof excerpt === 'string' && excerpt.trim()
    return {
      id,
      seq: event.sequence_no,
      text:
        text && event.actor === 'participant' && event.event_type.startsWith('participant.utterance.')
          ? text
          : '原始事件 · ' + event.event_type,
      utterance:
        !!text && event.actor === 'participant' && event.event_type.startsWith('participant.utterance.'),
    }
  })
  // A claim is counted once, even when several Curator summaries cite the same source.
  const match = topics.find(
    (t) =>
      t.topic?.trim() &&
      t.source_event_ids.some((id) => claim.evidence_event_ids.includes(id)) &&
      !t.source_event_ids.some(missing),
  )
  return [
    {
      id: JSON.stringify([who.session || who.id, claim.claim_id]),
      who,
      claim,
      level: claim.evidence_level.split('_')[0],
      sources,
      label: match?.topic.trim(),
      summary: match?.summary,
      origin:
        claim.claim_origin === 'participant_report'
          ? '受访者自述'
          : claim.claim_origin === 'assistant_inference'
            ? '访谈助手推断'
            : '研究者解读',
    },
  ]
}
export async function sessionTalk(person: Person, signal?: AbortSignal): Promise<Talk | undefined> {
  if (!person.session || person.restricted) return
  const data = await api<Snapshot>(
    '/api/research/sessions/' + encodeURIComponent(person.session),
    'GET',
    undefined,
    signal,
  )
  if (data.session_id !== person.session || !data.consent?.accepted) return
  const events = new Map(data.events.map((e) => [e.event_id, e]))
  const obsolete = new Set(
    data.events.flatMap((e) => (e.payload?.correction_of ? [e.payload.correction_of] : [])),
  )
  // An isolated claim may share its event with an active one. Only suppress
  // events unique to isolated claims, including in the neighbouring answers.
  const isolated = new Set(data.claims.flatMap((c) => (c.quarantined ? c.evidence_event_ids : [])))
  if (isolated.size) {
    for (const claim of data.claims) {
      if (project(person, claim, events, obsolete, []).length)
        claim.evidence_event_ids.forEach((id) => isolated.delete(id))
    }
    isolated.forEach((id) => obsolete.add(id))
  }
  const cases = data.claims.flatMap((c) => project(person, c, events, obsolete, data.topic_summaries || []))
  const turns = data.events
    .filter(
      (e) =>
        e.actor === 'participant' &&
        ['participant.utterance.final', 'participant.utterance.corrected'].includes(e.event_type) &&
        !obsolete.has(e.event_id) &&
        !e.payload?.deleted &&
        typeof e.payload?.text === 'string' &&
        e.payload.text.trim(),
    )
    .map((e) => ({ id: e.event_id, seq: e.sequence_no, text: e.payload.text! }))
    .sort((a, b) => a.seq - b.seq)
  return { who: person, turns, cases }
}
