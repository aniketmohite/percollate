import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom'
import { ProtectedRoute } from './components/ui'
import { JOURNEY_STEPS, ProjectJourney } from './journey/ProjectJourney'
import { LoginPage, RegisterPage } from './pages/AuthPages'
import { NewProjectPage, ProjectsPage } from './pages/ProjectsPage'
import { LegacyBidRedirect, LegacyWorkbookRedirect, ProjectWorkspace } from './features/project/ProjectWorkspace'

/**
 * Bid journey: /projects/new → /projects/:id/files → /review → /decision. The detailed evidence views (complete requirement table,
 * spreadsheet inspector, model health, auction records, simulation policy) live under /projects/:id/details/:section.
 */
export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/projects" element={<ProtectedRoute><ProjectsPage /></ProtectedRoute>} />
      <Route path="/projects/new" element={<ProtectedRoute><NewProjectPage /></ProtectedRoute>} />
      <Route path="/projects/:id" element={<ProtectedRoute><ProjectJourney /></ProtectedRoute>} />
      <Route path="/projects/:id/details" element={<ProtectedRoute><DetailsHome /></ProtectedRoute>} />
      <Route path="/projects/:id/details/:section" element={<ProtectedRoute><ProjectWorkspace /></ProtectedRoute>} />
      {/* Earlier URLs (separate model and bid workbenches, the earlier workspace sections) redirect to the relevant new place. */}
      <Route path="/projects/:id/workbooks/:sid" element={<ProtectedRoute><LegacyWorkbookRedirect /></ProtectedRoute>} />
      <Route path="/projects/:id/bid" element={<ProtectedRoute><LegacyBidRedirect /></ProtectedRoute>} />
      <Route path="/projects/:id/:step" element={<ProtectedRoute><StepOrLegacy /></ProtectedRoute>} />
      <Route path="*" element={<Navigate to="/projects" replace />} />
    </Routes>
  )
}

function DetailsHome() {
  const { id = '' } = useParams()
  return <Navigate to={`/projects/${id}/details/tender`} replace />
}

/** /projects/:id/files|review|decision are journey steps; the earlier section URLs redirect. */
function StepOrLegacy() {
  const { id = '', step = '' } = useParams()
  const { search } = useLocation()
  if ((JOURNEY_STEPS as string[]).includes(step)) return <ProjectJourney />
  const legacy: Record<string, string> = { documents: 'files', overview: '', tender: 'details/tender', model: 'details/model', market: 'details/market' }
  const to = legacy[step]
  return <Navigate to={to === undefined ? `/projects/${id}` : `/projects/${id}${to ? '/' + to : ''}${to?.startsWith('details') ? search : ''}`} replace />
}
