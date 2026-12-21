/**
 * 应用路由（docs/architecture/08-frontend-design.md §2.1）。
 * P0 六个业务页面加 404；不创建 P1 的 /versions、/settings、/login。
 */

import { Navigate, Route, Routes } from 'react-router-dom';

import { MainLayout } from '@/layouts/MainLayout';
import { ChatPage } from '@/pages/ChatPage';
import { DashboardPage } from '@/pages/DashboardPage';
import { DocumentDetailPage } from '@/pages/DocumentDetailPage';
import { GraphPage } from '@/pages/GraphPage';
import { LibraryPage } from '@/pages/LibraryPage';
import { NotFoundPage } from '@/pages/NotFoundPage';

export function AppRoutes(): React.ReactElement {
  return (
    <Routes>
      <Route path="/" element={<MainLayout />}>
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="library" element={<LibraryPage />} />
        <Route path="library/documents/:documentId" element={<DocumentDetailPage />} />
        <Route path="graph" element={<GraphPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
      <Route path="chat/:sessionId?" element={<ChatPage />} />
    </Routes>
  );
}
