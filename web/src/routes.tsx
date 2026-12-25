// The app's route tree, shared by main.tsx, jsdom tests, and Storybook stories.
import { RouteError } from 'strata-react'
import type { RouteObject } from 'react-router'
import { ArmsScreen } from './screens/ArmsScreen'
import { Layout } from './screens/Layout'
import { BenchDetailScreen } from './screens/BenchDetailScreen'
import { BenchScreen } from './screens/BenchScreen'
import { LearningsScreen } from './screens/LearningsScreen'
import { NotFoundScreen } from './screens/NotFoundScreen'
import { ClustersScreen } from './screens/ClustersScreen'
import { ProblemsScreen } from './screens/ProblemsScreen'
import { AuthoringRunScreen } from './screens/AuthoringRunScreen'
import { AuthoringScreen } from './screens/AuthoringScreen'
import { RoundReviewScreen } from './screens/RoundReviewScreen'
import { RoundReviewsScreen } from './screens/RoundReviewsScreen'
import { ReviewsScreen } from './screens/ReviewsScreen'
import { RunDetailScreen } from './screens/RunDetailScreen'
import { RunsScreen } from './screens/RunsScreen'
import { SettingsScreen } from './screens/SettingsScreen'
import { SystemScreen } from './screens/SystemScreen'
import { TemplatesScreen } from './screens/TemplatesScreen'
import { VectoriseDetailScreen } from './screens/VectoriseDetailScreen'
import { VectoriseScreen } from './screens/VectoriseScreen'

export const routes: RouteObject[] = [
  {
    element: <Layout />,
    // a throw outside the shell's own boundaries shows Strata's page, not the router's
    errorElement: <RouteError />,
    children: [
      { index: true, element: <RunsScreen /> },
      { path: 'runs/:id', element: <RunDetailScreen /> },
      { path: 'vectorise', element: <VectoriseScreen /> },
      { path: 'vectorise/:id', element: <VectoriseDetailScreen /> },
      { path: 'reviews', element: <ReviewsScreen /> },
      { path: 'reviews/arms', element: <ArmsScreen /> },
      { path: 'authoring', element: <AuthoringScreen /> },
      { path: 'authoring/:id', element: <AuthoringRunScreen /> },
      { path: 'round-reviews', element: <RoundReviewsScreen /> },
      { path: 'round-reviews/:id', element: <RoundReviewScreen /> },
      { path: 'bench', element: <BenchScreen /> },
      { path: 'bench/:id', element: <BenchDetailScreen /> },
      { path: 'issues', element: <ClustersScreen /> },
      { path: 'problems', element: <ProblemsScreen /> },
      { path: 'learnings', element: <LearningsScreen /> },
      { path: 'templates', element: <TemplatesScreen /> },
      { path: 'system', element: <SystemScreen /> },
      { path: 'settings', element: <SettingsScreen /> },
      { path: '*', element: <NotFoundScreen /> },
    ],
  },
]
