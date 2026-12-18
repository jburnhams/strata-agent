// The frame every screen shares: product name, side nav and the main region, from Strata's AppShell.
import {
  Activity,
  AlertTriangle,
  FilePen,

  Boxes,
  Gauge,
  GitPullRequest,
  Layers,
  ListChecks,
  Lightbulb,
  PenTool,
  Server,
  Settings,
} from 'lucide-react'
import { Outlet } from 'react-router'
import { AppShell, type NavItem } from 'strata-react'

export const nav: NavItem[] = [
  { to: '/', label: 'Runs', icon: Activity, end: true },
  { to: '/vectorise', label: 'Vectorise', icon: PenTool },
  { to: '/reviews', label: 'Reviews', icon: GitPullRequest },
  { to: '/round-reviews', label: 'Round reviews', icon: ListChecks },
  { to: '/authoring', label: 'Authoring', icon: FilePen },
  { to: '/bench', label: 'Benchmark', icon: Gauge },
  { to: '/issues', label: 'Issues', icon: Boxes },
  { to: '/problems', label: 'Problems', icon: AlertTriangle },
  { to: '/learnings', label: 'Learnings', icon: Lightbulb },
  { to: '/templates', label: 'Templates', icon: Layers },
  { to: '/system', label: 'System', icon: Server },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export const product = 'strata-agent'

export function Layout() {
  return (
    <AppShell product={product} nav={nav}>
      <div className="grid max-w-5xl gap-8 pb-16">
        <Outlet />
      </div>
    </AppShell>
  )
}
