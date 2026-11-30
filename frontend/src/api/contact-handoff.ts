import { request } from './client'

/** 联系人交接 / 代办授权接口封装，参数与后端 /api/contact 路由保持一致。 */

export type ApiResult = {
  ok: boolean
  message: string
  [key: string]: unknown
}

function query(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value))
    }
  })
  return search.toString()
}

async function postJson(path: string, params: Record<string, string | number | boolean | undefined | null> = {}): Promise<ApiResult> {
  const response = await request(`${path}?${query(params)}`, { method: 'POST' })
  return (await response.json()) as ApiResult
}

async function getJson(path: string): Promise<ApiResult> {
  const response = await request(path)
  if (!response.ok) throw new Error('联系人交接数据读取失败')
  return (await response.json()) as ApiResult
}

export function registerFamilyContact(elderId: number, name: string, phone: string, relation = '家属'): Promise<ApiResult> {
  return postJson(`/api/contact/elders/${elderId}/contacts`, { name, phone, relation })
}

export function listFamilyContacts(elderId: number): Promise<ApiResult> {
  return getJson(`/api/contact/elders/${elderId}/contacts`)
}

export function grantContactProxy(rescueId: number, notifyId: number, contactId: number): Promise<ApiResult> {
  return postJson(`/api/contact/rescues/${rescueId}/grant-proxy`, { notify_id: notifyId, contact_id: contactId })
}

export function listAuthorizations(rescueId: number): Promise<ApiResult> {
  return getJson(`/api/contact/rescues/${rescueId}/authorizations`)
}

export function recordContactAttempt(
  notifyId: number,
  contactName: string,
  phone: string,
  result: string,
  method = '电话',
): Promise<ApiResult> {
  return postJson(`/api/contact/notifies/${notifyId}/attempts`, {
    contact_name: contactName,
    phone,
    method,
    result,
  })
}

export function submitFamilyReply(
  notifyId: number,
  contactName: string,
  phone: string,
  replyContent: string,
  late = false,
): Promise<ApiResult> {
  return postJson(`/api/contact/notifies/${notifyId}/replies`, {
    contact_name: contactName,
    phone,
    reply_content: replyContent,
    late,
  })
}

export function createSupplementQuestion(notifyId: number, content: string): Promise<ApiResult> {
  return postJson(`/api/contact/notifies/${notifyId}/supplements`, { content })
}

export function dispatchSupplement(supplementId: number): Promise<ApiResult> {
  return postJson(`/api/contact/supplements/${supplementId}/dispatch`)
}

export function holdSupplement(supplementId: number): Promise<ApiResult> {
  return postJson(`/api/contact/supplements/${supplementId}/hold`)
}

export function reassignSupplement(supplementId: number, contactId: number): Promise<ApiResult> {
  return postJson(`/api/contact/supplements/${supplementId}/reassign`, { contact_id: contactId })
}

export function submitSupplementReply(
  supplementId: number,
  contactName: string,
  phone: string,
  replyContent: string,
): Promise<ApiResult> {
  return postJson(`/api/contact/supplements/${supplementId}/reply`, {
    contact_name: contactName,
    phone,
    reply_content: replyContent,
  })
}

export function openNextRound(rescueId: number): Promise<ApiResult> {
  return postJson(`/api/contact/rescues/${rescueId}/next-round`)
}

export function contactTrace(rescueId: number): Promise<ApiResult> {
  return getJson(`/api/contact/rescues/${rescueId}/trace`)
}
