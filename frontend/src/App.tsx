import { Route, Routes } from 'react-router-dom';
import RootLayout from './layouts/RootLayout';
import AnalyzePage from './pages/AnalyzePage';
import HistoryPage from './pages/HistoryPage';
import HomePage from './pages/HomePage';
import LoginPage from './pages/LoginPage';
import ReportPage from './pages/ReportPage';
import SamplePage from './pages/SamplePage';
import SharedPage from './pages/SharedPage';

export default function App() {
  return (
    <Routes>
      <Route element={<RootLayout />}>
        <Route index element={<HomePage />} />
        <Route path="analyze" element={<AnalyzePage />} />
        <Route path="report" element={<ReportPage />} />
        <Route path="sample" element={<SamplePage />} />
        <Route path="login" element={<LoginPage />} />
        <Route path="history" element={<HistoryPage />} />
        <Route path="shared/:token" element={<SharedPage />} />
      </Route>
    </Routes>
  );
}
