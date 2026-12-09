// Made up values for the token sample page. No other page may import them.

export const runsPerDay = [
  ['21 Nov', 18, 9, 3], ['22 Nov', 22, 11, 4], ['23 Nov', 20, 14, 3], ['24 Nov', 27, 13, 6], ['25 Nov', 31, 16, 5],
  ['26 Nov', 29, 19, 8], ['27 Nov', 34, 18, 7], ['28 Nov', 38, 17, 9], ['29 Nov', 33, 21, 8], ['30 Nov', 36, 24, 6],
  ['1 Dec', 41, 23, 9], ['2 Dec', 44, 22, 11], ['3 Dec', 42, 26, 10], ['4 Dec', 47, 28, 9],
].map(([day, workspace, backend, healing]) => ({ day, workspace, backend, healing }));

export const casesPerRequirement = [
  { requirement: 'Checkout', cases: 32 },
  { requirement: 'Sign in', cases: 26 },
  { requirement: 'Search', cases: 19 },
  { requirement: 'Returns', cases: 14 },
  { requirement: 'Profile', cases: 9 },
];

export const coverage = [
  { key: 'approved', label: 'Scenarios approved', percent: 91 },
  { key: 'scripted', label: 'Cases with a script', percent: 78 },
  { key: 'frozen', label: 'Scripts frozen', percent: 64 },
];

export const runs = [
  { time: '09:42', name: 'Pay with a saved card', requirement: 'Checkout', kind: 'Workspace', status: 'passed', duration: '0:48' },
  { time: '09:31', name: 'Reject an expired coupon', requirement: 'Checkout', kind: 'Backend', status: 'failed', duration: '1:12' },
  { time: '09:30', name: 'Sign in with a wrong password', requirement: 'Sign in', kind: 'Backend', status: 'running', duration: '0:20' },
  { time: '09:12', name: 'Filter results by size', requirement: 'Search', kind: 'Workspace', status: 'passed', duration: '0:37' },
  { time: '08:55', name: 'Start a return without a receipt', requirement: 'Returns', kind: 'Backend', status: 'queued', duration: '' },
] as const;
