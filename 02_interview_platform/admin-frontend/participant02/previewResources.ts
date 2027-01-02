// No interview credentials, server writes, or persistent drafts in the gallery.
export const transient = {
  getItem: (_key: string) => null,
  setItem: (_key: string, _value: string) => {},
  removeItem: (_key: string) => {},
}
const uploads = new Map<string, File>()
export async function attach(file: File) {
  const id = crypto.randomUUID()
  uploads.set(id, file)
  return id
}
export const clearUploads = () => uploads.clear()
export async function previewRequest(path: string, init?: RequestInit): Promise<Response> {
  if (path.endsWith('/media/upload') && init?.body instanceof FormData) {
    const file = init.body.get('file')
    if (file instanceof File) return Response.json({ media: [{ asset_id: await attach(file) }] })
  }
  if (path.includes('/knowledge/resources/')) return Response.json({ data: [] })
  const file = uploads.get(path.split('/').pop()!)
  return file ? new Response(file) : new Response(null, { status: 404 })
}
