import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AppLayout } from '@/components/layout/AppLayout';
import { HealthProvider } from '@/hooks/useHealth';
import Dashboard from '@/pages/Dashboard';
import CallSimulator from '@/pages/CallSimulator';
import Schedule from '@/pages/Schedule';
import CustomersVisits from '@/pages/CustomersVisits';
import WaitingList from '@/pages/WaitingList';
import HumanReview from '@/pages/HumanReview';
import AgentWorkflow from '@/pages/AgentWorkflow';
import KnowledgeBase from '@/pages/KnowledgeBase';
import LogsObservability from '@/pages/LogsObservability';
import TestLab from '@/pages/TestLab';

export default function App() {
  return (
    <HealthProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/" element={<Dashboard />} />
            <Route path="/simulator" element={<CallSimulator />} />
            <Route path="/schedule" element={<Schedule />} />
            <Route path="/visits" element={<CustomersVisits />} />
            <Route path="/waiting-list" element={<WaitingList />} />
            <Route path="/human-review" element={<HumanReview />} />
            <Route path="/workflow" element={<AgentWorkflow />} />
            <Route path="/knowledge-base" element={<KnowledgeBase />} />
            <Route path="/logs" element={<LogsObservability />} />
            <Route path="/test-lab" element={<TestLab />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </HealthProvider>
  );
}
