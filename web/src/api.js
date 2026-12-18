const csrf = () => document.cookie.match(/csrftoken=([^;]+)/)?.[1] || ''

export async function api(path, body) {
  const res = await fetch('/api/' + path, {
    method: body === undefined ? 'GET' : 'POST',
    credentials: 'same-origin',
    headers: body === undefined ? {} : { ...(body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), 'X-CSRFToken': csrf() },
    body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
  })
  const data = await res.json().catch(() => ({}))
  const fallback = res.status === 403 ? 'Session expired or origin check failed — please refresh the page and try again.' : 'Something went wrong'
  if (!res.ok) throw Object.assign(new Error(data.error || fallback), { status: res.status, fields: data.fields })
  return data
}
