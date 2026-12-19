/**
 * 通用占位页。
 *
 * 明确标注"尚未实现"，禁止用假数据伪装成真实功能。
 */

import { Alert, Card, Typography } from 'antd';

const { Title, Paragraph, Text } = Typography;

interface PlaceholderPageProps {
  title: string;
  description: string;
  planned: string[];
  owner: string;
}

export function PlaceholderPage({
  title,
  description,
  planned,
  owner,
}: PlaceholderPageProps): React.ReactElement {
  return (
    <Card>
      <Title level={4}>{title}</Title>
      <Paragraph type="secondary">{description}</Paragraph>

      <Alert
        type="info"
        showIcon
        message="该页面尚未实现"
        description={
          <Text>
            当前处于阶段四（工程初始化），本页只有路由占位，<Text strong>没有任何真实功能</Text>。
            计划实现内容见下方清单。负责人：<Text strong>{owner}</Text>。
          </Text>
        }
      />

      <Title level={5} style={{ marginTop: 20 }}>
        计划实现内容
      </Title>
      <ul style={{ paddingLeft: 20 }}>
        {planned.map((item) => (
          <li key={item} style={{ marginBottom: 4 }}>
            <Text type="secondary">{item}</Text>
          </li>
        ))}
      </ul>
    </Card>
  );
}
