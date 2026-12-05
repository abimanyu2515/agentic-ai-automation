import type { Metadata } from 'next';
import { ScenarioReviewPage } from '@/components/scenarios/scenario-review-page';

export const metadata: Metadata = { title: 'Scenario review' };

export default async function ScenarioReview({ params }: { params: Promise<{ projectId: string }> }) {
  return <ScenarioReviewPage projectId={(await params).projectId} />;
}
