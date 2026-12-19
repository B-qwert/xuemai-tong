/**
 * 主布局。
 *
 * 阶段四只有骨架：侧边导航 + 内容区 + 页脚隐私提示。
 * 完整视觉设计由队员 C 后续负责。
 */

import { Layout, Menu, Typography } from 'antd';
import { BookOutlined, HomeOutlined, MessageOutlined, ShareAltOutlined } from '@ant-design/icons';
import { Link, Outlet, useLocation } from 'react-router-dom';

import { APP_NAME_SHORT, APP_VERSION } from '@/config';

const { Header, Sider, Content, Footer } = Layout;
const { Text } = Typography;

const MENU_ITEMS = [
  { key: '/dashboard', icon: <HomeOutlined />, label: <Link to="/dashboard">概览</Link> },
  { key: '/library', icon: <BookOutlined />, label: <Link to="/library">资料管理</Link> },
  { key: '/chat', icon: <MessageOutlined />, label: <Link to="/chat">智能问答</Link> },
  { key: '/graph', icon: <ShareAltOutlined />, label: <Link to="/graph">知识脉络</Link> },
];

export function MainLayout(): React.ReactElement {
  const location = useLocation();
  // 找到当前路径匹配的菜单项（支持子路径）
  const selectedKey =
    MENU_ITEMS.find((item) => location.pathname.startsWith(item.key))?.key ?? '/dashboard';

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Header
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 12,
          background: '#001529',
          paddingInline: 24,
        }}
      >
        <Text strong style={{ color: '#fff', fontSize: 18 }}>
          {APP_NAME_SHORT}
        </Text>
        <Text style={{ color: 'rgba(255,255,255,0.65)', fontSize: 12 }}>
          跨学期个人资料的 RAG 知识脉络引擎
        </Text>
        <Text style={{ color: 'rgba(255,255,255,0.45)', fontSize: 12, marginLeft: 'auto' }}>
          v{APP_VERSION} · 阶段四工程骨架
        </Text>
      </Header>

      <Layout>
        <Sider width={180} theme="light">
          <Menu mode="inline" selectedKeys={[selectedKey]} items={MENU_ITEMS} style={{ height: '100%' }} />
        </Sider>

        <Content style={{ padding: 24, background: '#f5f5f5' }}>
          <Outlet />
        </Content>
      </Layout>

      <Footer style={{ textAlign: 'center', padding: '12px 24px', background: '#fafafa' }}>
        <Text type="secondary" style={{ fontSize: 12 }}>
          本系统采用本地向量化 + 云端大模型生成的混合架构。原始文档存于本机，但
          <Text strong style={{ fontSize: 12 }}>
            {' '}
            检索片段会发送至 DeepSeek API{' '}
          </Text>
          ，不是完全本地化系统。
        </Text>
      </Footer>
    </Layout>
  );
}
