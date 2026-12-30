import { useEffect, useState } from 'react'
import { errorMessage } from './api'

// Callers pass stable API functions. A late response cannot overwrite a refresh.
export function useResource<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    let active = true
    setLoading(true)
    setError('')
    load()
      .then(result => { if (active) setData(result) })
      .catch(err => { if (active) setError(errorMessage(err)) })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [load, revision])

  return { data, error, loading, refresh: () => setRevision(n => n + 1) }
}
