/**
 * 应用路由。
 *
 * 阶段四只实现 P0 六个页面中的 4 个（其余用占位）：
 *   /dashboard  概览（已实现骨架）
 *   /library    资料管理（占位）
 *   /chat       智能问答（占位）
 *   /graph      知识脉络（占位）
 *
 * P1 页面（/versions、/settings、/login）**不创建**。
 */

import { Navigate, Route, Routes } from 'react-router-dom';

import { MainLayout } from '@/layouts/MainLayout';
import { ChatPage } from '@/pages/ChatPage';
import { DashboardPage } from '@/pages/DashboardPage';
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
        <Route path="chat" element={<ChatPage />} />
        <Route path="graph" element={<GraphPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
