import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  Search, Filter, ArrowUpDown, Eye, GitCompare, ListChecks, Trash2, X,
} from 'lucide-react'
import toast from 'react-hot-toast'
import { recruiterApi } from '../../api'
import ScoreRing from '../../components/ui/ScoreRing'
import { scoreColor, formatDate } from '../../utils/helpers'

export default function CandidatesList() {
  const [params, setParams] = useSearchParams()
  const [screenings, setScreenings] = useState([])
  const [screeningId, setScreeningId] = useState('')
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  const [minScore, setMinScore] = useState(0)
  const [sortKey, setSortKey] = useState('overall_score')
  const [sortDir, setSortDir] = useState('desc')
  const [selected, setSelected] = useState([])
  const [selectionMode, setSelectionMode] = useState(false)
  const [deleting, setDeleting] = useState(false)

  const loadCandidates = (id = screeningId) => {
    if (!id) {
      setData(null)
      setLoading(false)
      return
    }
    setLoading(true)
    setData(null)
    recruiterApi.screening(id)
      .then(({ data }) => {
        setData(data)
        setScreenings(current => current.map(item => (
          item.id === data.screening.id
            ? {
                ...item,
                ...data.screening,
                count: data.screening.candidate_count,
                average: data.screening.average_score,
              }
            : item
        )))
      })
      .catch(err => toast.error(err.response?.data?.error || 'Failed to load candidates'))
      .finally(() => setLoading(false))
  }

  const chooseScreening = (id) => {
    const nextId = String(id || '')
    setScreeningId(nextId)
    setSelected([])
    setSelectionMode(false)
    const nextParams = new URLSearchParams(params)
    if (nextId) nextParams.set('screening_id', nextId)
    else nextParams.delete('screening_id')
    setParams(nextParams, { replace: true })
    loadCandidates(nextId)
  }

  const loadScreenings = async () => {
    try {
      const { data: saved } = await recruiterApi.screenings()
      setScreenings(saved)
      const requested = params.get('screening_id')
      const initial = saved.find(s => String(s.id) === requested) || saved[0]
      if (initial) {
        setScreeningId(String(initial.id))
        if (requested !== String(initial.id)) {
          const nextParams = new URLSearchParams(params)
          nextParams.set('screening_id', initial.id)
          setParams(nextParams, { replace: true })
        }
        await loadCandidates(String(initial.id))
      } else {
        setScreeningId('')
        setData(null)
        setLoading(false)
      }
    } catch (err) {
      toast.error(err.response?.data?.error || 'Failed to load screenings')
      setLoading(false)
    }
  }

  useEffect(() => { loadScreenings() }, [])

  if (loading) return (
    <div className="space-y-3">
      {[...Array(5)].map((_, i) => <div key={i} className="h-16 skeleton rounded-xl" />)}
    </div>
  )

  const candidates = (data?.candidates || []).filter(c =>
    (!search || c.candidate_name?.toLowerCase().includes(search.toLowerCase())) &&
    c.overall_score >= minScore
  )

  const sorted = [...candidates].sort((a, b) => {
    const va = a[sortKey] ?? 0, vb = b[sortKey] ?? 0
    return sortDir === 'asc' ? va - vb : vb - va
  })

  const toggleSort = (key) => {
    if (sortKey === key) setSortDir(d => d === 'asc' ? 'desc' : 'asc')
    else { setSortKey(key); setSortDir('desc') }
  }

  const toggleSelect = (id) => {
    setSelected(prev => prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id])
  }

  const enterSelectionMode = () => {
    setSelected([])
    setSelectionMode(true)
  }

  const cancelSelection = () => {
    setSelected([])
    setSelectionMode(false)
  }

  const deleteCandidate = async (candidate) => {
    const confirmed = window.confirm(
      `Remove ${candidate.candidate_name} from Candidates Tested? This permanently deletes the analysis and its results. The resume stays in your resumes so you can test it again.`
    )
    if (!confirmed) return

    setDeleting(true)
    try {
      await recruiterApi.deleteCandidate(candidate.analysis_id, screeningId)
      setSelected(prev => prev.filter(id => id !== candidate.analysis_id))
      toast.success('Candidate deleted')
      loadCandidates()
    } catch (err) {
      toast.error(err.response?.data?.error || 'Failed to delete candidate')
    } finally {
      setDeleting(false)
    }
  }

  const deleteSelected = async () => {
    if (selected.length === 0) return
    const confirmed = window.confirm(
      `Remove ${selected.length} selected candidate${selected.length === 1 ? '' : 's'} from Candidates Tested? This permanently deletes their analyses and results. The resumes stay in your resumes so you can test them again.`
    )
    if (!confirmed) return

    setDeleting(true)
    try {
      const { data: result } = await recruiterApi.deleteCandidates(selected, screeningId)
      toast.success(`${result.deleted_count} candidate${result.deleted_count === 1 ? '' : 's'} deleted`)
      cancelSelection()
      loadCandidates()
    } catch (err) {
      toast.error(err.response?.data?.error || 'Failed to delete candidates')
    } finally {
      setDeleting(false)
    }
  }

  const deleteScreening = async (screening) => {
    if (!window.confirm(`Delete "${screening.name}" and all of its candidate results? This cannot be undone.`)) return
    try {
      await recruiterApi.deleteScreening(screening.id)
      const remaining = screenings.filter(item => item.id !== screening.id)
      setScreenings(remaining)
      toast.success('Screening deleted')
      if (String(screening.id) === screeningId) {
        const next = remaining[0]
        setSelected([])
        if (next) chooseScreening(next.id)
        else chooseScreening('')
      }
    } catch (err) {
      toast.error(err.response?.data?.error || 'Failed to delete screening')
    }
  }

  const summary = data?.summary || {}
  const activeScreening = screenings.find(s => String(s.id) === screeningId)

  return (
    <div className="space-y-5 max-w-6xl">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="page-title">Candidates</h1>
        <div className="flex flex-wrap items-center gap-2">
          {selected.length >= 2 && (
            <Link
              to={`/recruiter/compare?ids=${selected.join(',')}&screening_id=${screeningId}`}
              className="btn-primary text-sm"
            >
              <GitCompare size={15} /> Compare {selected.length} Selected
            </Link>
          )}
          {selectionMode ? (
            <>
              <span className="text-sm text-[var(--text-secondary)]">
                {selected.length} selected
              </span>
              <button
                onClick={() => setSelected(sorted.map(c => c.analysis_id))}
                disabled={deleting || sorted.length === 0}
                className="btn-secondary text-sm"
              >
                Select All
              </button>
              <button
                onClick={deleteSelected}
                disabled={deleting || selected.length === 0}
                className="btn-primary text-sm bg-red-600 hover:bg-red-700"
              >
                <Trash2 size={15} /> {deleting ? 'Deleting…' : 'Delete Selected'}
              </button>
              <button
                onClick={cancelSelection}
                disabled={deleting}
                className="btn-ghost text-sm"
              >
                <X size={15} /> Cancel
              </button>
            </>
          ) : (
            <button
              onClick={enterSelectionMode}
              disabled={deleting}
              className="btn-secondary text-sm"
            >
              <ListChecks size={15} /> Select
            </button>
          )}
        </div>
      </div>

      <section className="space-y-3">
        <h2 className="section-title">Saved screenings</h2>
        <div className="card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-[var(--border)] bg-[var(--surface-secondary)] text-xs font-semibold text-[var(--text-muted)]">
                  <th className="px-4 py-3 text-left">Run name</th>
                  <th className="px-4 py-3 text-left">JD title</th>
                  <th className="px-4 py-3 text-right">Candidates</th>
                  <th className="px-4 py-3 text-right">Average score</th>
                  <th className="px-4 py-3 text-left">Date</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border)]">
                {screenings.map(screening => (
                  <tr key={screening.id} className="hover:bg-[var(--surface-secondary)]">
                    <td className="px-4 py-3 font-medium text-[var(--text-primary)]">{screening.name}</td>
                    <td className="px-4 py-3 text-[var(--text-secondary)]">{screening.job_title}</td>
                    <td className="px-4 py-3 text-right">{screening.count}</td>
                    <td className="px-4 py-3 text-right">{screening.average}%</td>
                    <td className="px-4 py-3 text-[var(--text-muted)]">{formatDate(screening.created_at)}</td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      <button onClick={() => chooseScreening(screening.id)} className="btn-secondary text-xs py-1.5 px-3">
                        Open
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteScreening(screening)}
                        aria-label={`Delete ${screening.name}`}
                        title="Delete screening and its results"
                        className="btn-ghost text-red-500 dark:text-red-400 p-2"
                      >
                        <Trash2 size={15} />
                      </button>
                    </td>
                  </tr>
                ))}
                {screenings.length === 0 && (
                  <tr><td colSpan={6} className="py-8 text-center text-[var(--text-muted)]">No saved screenings yet. Rank resumes from Upload Resumes to create one.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <label htmlFor="screening-filter" className="text-sm text-[var(--text-secondary)]">Screening</label>
          <select
            id="screening-filter"
            className="input py-1.5 text-sm max-w-sm"
            value={screeningId}
            onChange={event => chooseScreening(event.target.value)}
            disabled={screenings.length === 0}
          >
            {screenings.map(screening => (
              <option key={screening.id} value={screening.id}>{screening.name} — {screening.job_title}</option>
            ))}
          </select>
        </div>
      </section>

      {activeScreening && (
        <div className="card p-4 space-y-3">
          <div className="font-semibold text-[var(--text-primary)]">
            Showing: {activeScreening.name} - Job: {activeScreening.job_title}
          </div>
          <details className="text-sm">
            <summary className="cursor-pointer text-[var(--accent)]">View job description</summary>
            <p className="mt-3 whitespace-pre-wrap text-[var(--text-secondary)]">{activeScreening.job_text}</p>
          </details>
        </div>
      )}

      {/* Summary row */}
      <div className="grid grid-cols-4 gap-3">
        {[
          { label: 'Total',             value: summary.total || 0,              color: 'text-[var(--text-primary)]' },
          { label: 'Shortlisted (≥70%)', value: summary.shortlisted || 0,       color: 'text-green-600 dark:text-green-400' },
          { label: 'Needs Review',       value: summary.needs_review || 0,      color: 'text-amber-600 dark:text-amber-400' },
          { label: 'Average Score',      value: `${summary.average_score || 0}%`, color: 'text-[var(--accent)]' },
        ].map(({ label, value, color }) => (
          <div key={label} className="card p-4 text-center">
            <div className={`text-2xl font-bold ${color}`}>{value}</div>
            <div className="text-xs text-[var(--text-muted)] mt-0.5">{label}</div>
          </div>
        ))}
      </div>

      {/* Filters */}
      <div className="flex gap-3 flex-wrap">
        <div className="relative">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--text-muted)]" />
          <input
            className="input pl-8 w-56"
            placeholder="Search candidate…"
            value={search}
            onChange={e => setSearch(e.target.value)}
          />
        </div>
        <div className="flex items-center gap-2">
          <Filter size={14} className="text-[var(--text-muted)]" />
          <select
            className="input py-1.5 text-sm w-44"
            value={minScore}
            onChange={e => setMinScore(Number(e.target.value))}
          >
            <option value={0}>All scores</option>
            <option value={70}>≥ 70% (Shortlisted)</option>
            <option value={50}>≥ 50% (Moderate)</option>
            <option value={85}>≥ 85% (Excellent)</option>
          </select>
        </div>
        {selected.length > 0 && !selectionMode && (
          <button
            onClick={() => setSelected([])}
            className="btn-ghost text-xs text-red-500 dark:text-red-400"
          >
            Clear selection ({selected.length})
          </button>
        )}
      </div>

      {/* Table */}
      <div className="card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-[var(--border)] bg-[var(--surface-secondary)] text-xs font-semibold text-[var(--text-muted)]">
                <th className="px-4 py-3 text-left w-8">
                  <input
                    type="checkbox"
                    onChange={e => setSelected(e.target.checked ? sorted.map(c => c.analysis_id) : [])}
                    className="accent-[var(--accent)]"
                  />
                </th>
                <th className="px-4 py-3 text-left">Rank</th>
                <th className="px-4 py-3 text-left">Candidate</th>
                <th className="px-4 py-3 text-left">Job / Screening</th>
                <th className="px-4 py-3 text-left cursor-pointer hover:text-[var(--text-primary)] transition-colors" onClick={() => toggleSort('overall_score')}>
                  <span className="flex items-center gap-1">Score <ArrowUpDown size={12} /></span>
                </th>
                <th className="px-4 py-3 text-left cursor-pointer hover:text-[var(--text-primary)] transition-colors" onClick={() => toggleSort('skill_coverage')}>
                  <span className="flex items-center gap-1">Coverage <ArrowUpDown size={12} /></span>
                </th>
                <th className="px-4 py-3 text-left cursor-pointer hover:text-[var(--text-primary)] transition-colors" onClick={() => toggleSort('experience_years')}>
                  <span className="flex items-center gap-1">Exp <ArrowUpDown size={12} /></span>
                </th>
                <th className="px-4 py-3 text-left">Gaps</th>
                <th className="px-4 py-3 text-left">Status</th>
                <th className="px-4 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {sorted.length === 0 ? (
                <tr>
                  <td colSpan={10} className="py-16 text-center text-[var(--text-muted)]">
                    {activeScreening ? 'No candidates found in this screening' : 'No screening selected'}
                  </td>
                </tr>
              ) : sorted.map((c, i) => (
                <tr
                  key={c.analysis_id}
                  className={`transition-colors ${
                    selected.includes(c.analysis_id)
                      ? 'bg-primary-50 dark:bg-primary-900/20'
                      : 'hover:bg-[var(--surface-secondary)]'
                  }`}
                >
                  <td className="px-4 py-3">
                    <input
                      type="checkbox"
                      checked={selected.includes(c.analysis_id)}
                      onChange={() => toggleSelect(c.analysis_id)}
                      className="accent-[var(--accent)]"
                    />
                  </td>
                  <td className="px-4 py-3 text-[var(--text-muted)] font-medium">#{i + 1}</td>
                  <td className="px-4 py-3">
                    <div className="font-semibold text-[var(--text-primary)]">{c.candidate_name}</div>
                    <div className="text-xs text-[var(--text-muted)]">{c.email || '—'}</div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="font-medium text-[var(--text-primary)]">{c.job_title}</div>
                    <div className="text-xs text-[var(--text-muted)]">{activeScreening?.name}</div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <ScoreRing
                        score={c.overall_score}
                        color={scoreColor(c.overall_score)}
                        size={40}
                        showLabel={false}
                      />
                      <div>
                        <div className="font-bold text-[var(--text-primary)]">{c.overall_score}%</div>
                        <div className="text-xs text-[var(--text-muted)]">{c.match_label}</div>
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="text-[var(--text-primary)] font-medium">{c.skill_coverage}%</div>
                    <div className="text-xs text-[var(--text-muted)]">{c.fully_matched}/{c.total_requirements} matched</div>
                  </td>
                  <td className="px-4 py-3 text-[var(--text-secondary)]">{c.experience_years}y</td>
                  <td className="px-4 py-3">
                    <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                      c.missing > 0
                        ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
                        : 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400'
                    }`}>
                      {c.missing} missing
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                      c.overall_score >= 70
                        ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400'
                        : c.overall_score >= 50
                          ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400'
                          : 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
                    }`}>
                      {c.overall_score >= 70 ? 'Shortlisted' : c.overall_score >= 50 ? 'Review' : 'Not Suitable'}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <Link
                      to={`/recruiter/candidates/${c.analysis_id}`}
                      className="btn-secondary text-xs py-1.5 px-3 inline-flex items-center gap-1"
                    >
                      <Eye size={13} /> View
                    </Link>
                    <button
                      type="button"
                      onClick={() => deleteCandidate(c)}
                      disabled={deleting}
                      aria-label={`Delete ${c.candidate_name}`}
                      title="Delete candidate"
                      className="btn-ghost text-red-500 dark:text-red-400 p-2 disabled:opacity-50"
                    >
                      <Trash2 size={15} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
