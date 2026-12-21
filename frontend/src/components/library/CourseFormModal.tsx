import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Form, Input, InputNumber, Modal } from 'antd';

import { isApiError } from '@/api/client';
import type { Course, CourseCreate, CourseUpdate } from '@/types/library';

import classes from './FormModal.module.css';

interface CourseFormValues {
  name: string;
  code?: string;
  teacher?: string;
  credit?: number | null;
  sort_order?: number | null;
  description?: string;
}

interface CourseFormModalProps {
  open: boolean;
  semesterId: string | null;
  course: Course | null;
  onCancel: () => void;
  onSave: (payload: CourseCreate | CourseUpdate) => Promise<void>;
}

export function CourseFormModal({
  open,
  semesterId,
  course,
  onCancel,
  onSave,
}: CourseFormModalProps): React.ReactElement {
  const [form] = Form.useForm<CourseFormValues>();
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<{ code: string; message: string } | null>(null);
  const submittingRef = useRef(false);
  const editing = course !== null;

  useEffect(() => {
    if (!open) return;
    setSubmitError(null);
    form.setFieldsValue({
      name: course?.name ?? '',
      code: course?.code ?? '',
      teacher: course?.teacher ?? '',
      credit: course?.credit ?? undefined,
      sort_order: course?.sort_order ?? 0,
      description: course?.description ?? '',
    });
  }, [open, course, form]);

  const handleFinish = async (values: CourseFormValues): Promise<void> => {
    if (submittingRef.current) return;
    submittingRef.current = true;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const common = {
        name: values.name.trim(),
        code: values.code?.trim() ?? '',
        teacher: values.teacher?.trim() ?? '',
        credit: values.credit ?? undefined,
        sort_order: values.sort_order ?? 0,
        description: values.description?.trim() ?? '',
      };
      if (course) {
        const payload: CourseUpdate = common;
        await onSave(payload);
      } else {
        if (!semesterId) throw new Error('请先选择或创建一个学期。');
        const payload: CourseCreate = {
          ...common,
          semester_id: semesterId,
          code: common.code || undefined,
          teacher: common.teacher || undefined,
          description: common.description || undefined,
        };
        await onSave(payload);
      }
      onCancel();
    } catch (error) {
      setSubmitError(
        isApiError(error)
          ? { code: error.code, message: error.message }
          : {
              code: 'UNKNOWN',
              message: error instanceof Error ? error.message : '保存失败，请重试。',
            },
      );
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      title={editing ? '编辑课程' : '新建课程'}
      onCancel={() => {
        if (!submitting) onCancel();
      }}
      footer={null}
      width={600}
      maskClosable={!submitting}
      closable={!submitting}
    >
      <Form<CourseFormValues>
        form={form}
        layout="vertical"
        requiredMark="optional"
        className={classes.form}
        onFinish={(values) => void handleFinish(values)}
        disabled={submitting}
      >
        {editing && (
          <p className={classes.hint}>按 OpenAPI，课程归属的学期创建后不可通过编辑修改。</p>
        )}
        <Form.Item
          label="课程名称"
          name="name"
          rules={[
            { required: true, whitespace: true, message: '请输入课程名称' },
            { max: 100, message: '课程名称不超过 100 个字符' },
          ]}
        >
          <Input placeholder="例如：数据结构" maxLength={100} showCount autoFocus />
        </Form.Item>

        <div className={classes.gridTwo}>
          <Form.Item
            label="课程代码"
            name="code"
            rules={[{ max: 50, message: '课程代码不超过 50 个字符' }]}
          >
            <Input placeholder="例如：CS201" maxLength={50} />
          </Form.Item>
          <Form.Item
            label="授课教师"
            name="teacher"
            rules={[{ max: 50, message: '教师姓名不超过 50 个字符' }]}
          >
            <Input placeholder="可选" maxLength={50} />
          </Form.Item>
        </div>

        <div className={classes.gridTwo}>
          <Form.Item
            label="学分"
            name="credit"
            rules={[
              {
                validator: (_, value: unknown) => {
                  if (value === undefined || value === null) return Promise.resolve();
                  if (typeof value !== 'number' || value <= 0 || value > 20) {
                    return Promise.reject(new Error('学分应大于 0 且不超过 20'));
                  }
                  return Promise.resolve();
                },
              },
            ]}
          >
            {/* 不使用 InputNumber 的 min/max 自动夹断：超范围值应显示校验错误，而不是静默改成别的学分。 */}
            <InputNumber step={0.5} precision={1} placeholder="可选" style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item
            label="排序值"
            name="sort_order"
            rules={[
              {
                validator: (_, value: unknown) => {
                  if (value === undefined || value === null) return Promise.resolve();
                  if (typeof value !== 'number' || !Number.isInteger(value)) {
                    return Promise.reject(new Error('排序值必须为整数'));
                  }
                  return Promise.resolve();
                },
              },
            ]}
          >
            <InputNumber step={1} precision={0} placeholder="0" style={{ width: '100%' }} />
          </Form.Item>
        </div>

        <Form.Item
          label="课程简介"
          name="description"
          rules={[{ max: 1000, message: '课程简介不超过 1000 个字符' }]}
        >
          <Input.TextArea
            rows={3}
            maxLength={1000}
            showCount
            placeholder="可选：记录课程范围或学习重点"
          />
        </Form.Item>

        {submitError && (
          <Alert
            className={classes.error}
            type="error"
            showIcon
            message="保存失败"
            description={`${submitError.code} · ${submitError.message}`}
          />
        )}

        <div className={classes.actions}>
          <Button onClick={onCancel} disabled={submitting}>
            取消
          </Button>
          <Button type="primary" htmlType="submit" loading={submitting} disabled={submitting}>
            {editing ? '保存修改' : '创建课程'}
          </Button>
        </div>
      </Form>
    </Modal>
  );
}
