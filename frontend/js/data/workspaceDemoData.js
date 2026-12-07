/**
 * Demonstration Workspace Data — Meridian Credit Employee Portal
 *
 * IMPORTANT: All operational portfolio figures, queues, and sample applications
 * below are clearly labelled demonstration records until the Stage 2 application
 * backend and MySQL database are connected. They are NOT live production metrics
 * or model evaluation benchmarks.
 */

export const WORKSPACE_NAV_ITEMS = Object.freeze([
  { id: 'overview', label: 'Overview', route: '/workspace/overview', icon: 'grid' },
  { id: 'applications', label: 'Applications', route: '/workspace/applications', icon: 'fileText', badge: '148' },
  { id: 'decision-review', label: 'Decision Review', route: '/workspace/decision-review', icon: 'shieldCheck', badge: '26' },
  { id: 'reports', label: 'Reports', route: '/workspace/reports', icon: 'barChart' },
  { id: 'audit', label: 'Audit', route: '/workspace/audit', icon: 'clipboardList' },
]);

export const DEMO_PORTFOLIO_KPIS = Object.freeze([
  {
    id: 'active-apps',
    label: 'Active Applications',
    value: '148',
    tag: 'Demo',
    meta: '+12 submitted this week (sample)',
    accent: false,
  },
  {
    id: 'pending-review',
    label: 'Pending Underwriter Review',
    value: '26',
    tag: 'Queue',
    meta: '11 flagged for Stage 2 risk review',
    accent: true,
  },
  {
    id: 'risk-flag-rate',
    label: 'Stage 2 Risk Flag Rate',
    value: '21.6%',
    tag: '≥ 0.30',
    meta: 'Sample share exceeding 0.30 watch threshold',
    accent: false,
  },
  {
    id: 'pipeline-volume',
    label: 'Sample Pipeline Volume',
    value: '$2.46M',
    tag: 'Demo',
    meta: 'Avg. $16,620 requested principal',
    accent: false,
  },
]);

export const DEMO_REPAYMENT_RISK_SERIES = Object.freeze({
  riskBands: {
    title: 'Repayment Risk Overview',
    subtitle: 'Sample active applications grouped by Stage 2 default-probability band (0.30 review threshold).',
    labels: ['< 10% Low', '10–20%', '20–30% Watch', '30–45% Flagged', '> 45% High'],
    values: [42, 46, 28, 21, 11],
    flaggedFromIndex: 3,
    footerNote: 'Bars ≥ 30% indicate mandatory human underwriter review under Stage 2 policy.',
  },
  weeklyIntake: {
    title: 'Weekly Application Intake',
    subtitle: 'Illustrative weekly volume of incoming applications processed through Stage 1 & Stage 2.',
    labels: ['19 Oct', '26 Oct', '02 Nov', '09 Nov', '16 Nov', '23 Nov', '30 Nov'],
    values: [118, 126, 121, 134, 142, 139, 148],
    flaggedFromIndex: -1,
    footerNote: 'Illustrative 7-week demonstration intake trend pending MySQL persistence.',
  },
});

export const DEMO_STATUS_DISTRIBUTION = Object.freeze({
  labels: [
    'Approved After Review',
    'Pending Review',
    'Under Risk Review',
    'Declined After Review',
    'Incomplete / Withdrawn',
  ],
  values: [54, 26, 32, 24, 12],
  subtitle: 'Sample distribution of 148 applications across human-governed underwriting stages.',
});

export const DEMO_RECENT_APPLICATIONS = Object.freeze([
  {
    id: 'MC-2026-1047',
    applicant: 'Rohit Sharma',
    state: 'CA',
    purpose: 'Debt Consolidation',
    amount: 15000,
    dti: '16.4%',
    stage1Prob: '91.2%',
    stage1Verdict: 'Accepted proxy',
    stage2Risk: '14.8%',
    stage2Flag: false,
    status: 'Approved',
    submitted: '04 Dec 2026',
    note: 'Clean payment history, FICO 735, below Stage 2 threshold.',
  },
  {
    id: 'MC-2026-1048',
    applicant: 'Priya Nair',
    state: 'TX',
    purpose: 'Credit Card Refinancing',
    amount: 22000,
    dti: '29.8%',
    stage1Prob: '84.5%',
    stage1Verdict: 'Accepted proxy',
    stage2Risk: '38.4%',
    stage2Flag: true,
    status: 'Under Review',
    submitted: '04 Dec 2026',
    note: 'Stage 2 default probability exceeds 0.30; elevated revolving utilization (74%).',
  },
  {
    id: 'MC-2026-1049',
    applicant: 'Daniel Mercer',
    state: 'NY',
    purpose: 'Home Improvement',
    amount: 18500,
    dti: '21.0%',
    stage1Prob: '88.0%',
    stage1Verdict: 'Accepted proxy',
    stage2Risk: '24.2%',
    stage2Flag: false,
    status: 'Pending',
    submitted: '03 Dec 2026',
    note: 'Awaiting standard income verification document sign-off.',
  },
  {
    id: 'MC-2026-1050',
    applicant: 'Sneha Reddy',
    state: 'FL',
    purpose: 'Small Business',
    amount: 28000,
    dti: '35.2%',
    stage1Prob: '41.8%',
    stage1Verdict: 'Rejected proxy',
    stage2Risk: '52.6%',
    stage2Flag: true,
    status: 'Under Review',
    submitted: '03 Dec 2026',
    note: 'Tenure < 1 year historical artifact noted; escalated for senior credit officer review.',
  },
  {
    id: 'MC-2026-1051',
    applicant: 'Marcus Vance',
    state: 'IL',
    purpose: 'Major Purchase',
    amount: 12000,
    dti: '13.5%',
    stage1Prob: '94.1%',
    stage1Verdict: 'Accepted proxy',
    stage2Risk: '9.4%',
    stage2Flag: false,
    status: 'Approved',
    submitted: '02 Dec 2026',
    note: 'Prime credit profile (FICO 765); approved after underwriter review.',
  },
  {
    id: 'MC-2026-1052',
    applicant: 'Elena Morales',
    state: 'WA',
    purpose: 'Debt Consolidation',
    amount: 24500,
    dti: '38.9%',
    stage1Prob: '33.6%',
    stage1Verdict: 'Rejected proxy',
    stage2Risk: '61.2%',
    stage2Flag: true,
    status: 'Declined',
    submitted: '01 Dec 2026',
    note: 'Declined by Manager after manual affordability and recent delinquency review.',
  },
  {
    id: 'MC-2026-1053',
    applicant: 'Aarav Kulkarni',
    state: 'NJ',
    purpose: 'Auto & Mobility',
    amount: 14000,
    dti: '19.7%',
    stage1Prob: '86.3%',
    stage1Verdict: 'Accepted proxy',
    stage2Risk: '31.9%',
    stage2Flag: true,
    status: 'Pending',
    submitted: '01 Dec 2026',
    note: 'Borderline Stage 2 risk flag (31.9%); suggested 36-month term review.',
  },
]);

export const DEMO_PENDING_QUEUE = Object.freeze([
  {
    id: 'MC-2026-1048',
    applicant: 'Priya Nair',
    amount: '$22,000',
    risk: '38.4%',
    reason: 'Stage 2 Flag • Utilization 74%',
  },
  {
    id: 'MC-2026-1050',
    applicant: 'Sneha Reddy',
    amount: '$28,000',
    risk: '52.6%',
    reason: 'Tenure Disparity • DTI 35.2%',
  },
  {
    id: 'MC-2026-1053',
    applicant: 'Aarav Kulkarni',
    amount: '$14,000',
    risk: '31.9%',
    reason: 'Borderline Stage 2 (≥ 0.30)',
  },
  {
    id: 'MC-2026-1049',
    applicant: 'Daniel Mercer',
    amount: '$18,500',
    risk: '24.2%',
    reason: 'Income Verification Pending',
  },
]);

export const DEMO_NOTIFICATIONS = Object.freeze([
  {
    id: 'n1',
    title: 'Stage 2 Risk Flag — MC-2026-1048',
    body: 'Priya Nair ($22,000) crossed the 0.30 repayment risk watch threshold (38.4% demo score).',
    time: '12 mins ago',
    unread: true,
  },
  {
    id: 'n2',
    title: 'Human Review Requested — MC-2026-1050',
    body: 'Application flagged for < 1 year historical employment disparity check.',
    time: '48 mins ago',
    unread: true,
  },
  {
    id: 'n3',
    title: 'Demo Environment Active',
    body: 'Portfolio statistics use illustrative sample records pending MySQL integration.',
    time: 'Today, 09:00',
    unread: true,
  },
]);
