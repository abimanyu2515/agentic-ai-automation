import type { Metadata } from 'next';
import { TestCaseReviewPage } from '@/components/test-cases/test-case-review-page';

export const metadata: Metadata = { title: 'Test case review' };

export default async function TestCaseReview({ params }: { params: Promise<{ projectId: string }> }) {
  return <TestCaseReviewPage projectId={(await params).projectId} />;
}
