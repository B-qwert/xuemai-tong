import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Select } from 'antd';

import { isApiError } from '@/api/client';
import type { Semester, SemesterCreate, SemesterUpdate, TermNo } from '@/types/library';
import { TERM_NO_LABEL } from '@/utils/labels';

import classes from './FormModal.module.css';

interface SemesterFormValues {
  name: string;
  academic_year: string;
  term_no: TermNo;
  start_date?: string;
  end_date?: string;
  note?: string;
}

interface SemesterFormModalProps {
  open: boolean;
  semester: Semester | null;
  onCancel: () => void;
  onSave: (payload: SemesterCreate | SemesterUpdate) => Promise<void>;
}

function optionalDate(value: string | undefined): string | undefined {
  const trimmed = value?.trim();
  return trimmed ? trimmed : undefined;
}

export function SemesterFormModal({
  open,
  semester,
  onCancel,
  onSave,
}: SemesterFormModalProps): React.ReactElement {
  const [form] = Form.useForm<SemesterFormValues>();
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<{ code: string; message: string } | null>(null);
  const submittingRef = useRef(false);
  const editing = semester !== null;

  useEffect(() => {
    if (!open) return;
    setSubmitError(null);
    form.setFieldsValue({
      name: semester?.name ?? '',
      academic_year: semester?.academic_year ?? '',
      term_no: semester?.term_no ?? 1,
      start_date: semester?.start_date ?? '',
      end_date: semester?.end_date ?? '',
      note: semester?.note ?? '',
    });
  }, [open, semester, form]);

  const handleFinish = async (values: SemesterFormValues): Promise<void> => {
    if (submittingRef.current) return;
    submittingRef.current = true;
    setSubmitting(true);
    setSubmitError(null);
    try {
      if (semester) {
        const payload: SemesterUpdate = {
          name: values.name.trim(),
          // OpenAPI 的日期字段只允许 string；清空输入时不发送该字段，避免违反契约。
          start_date: optionalDate(values.start_date),
          end_date: optionalDate(values.end_date),
          note: values.note?.trim() ?? '',
        };
        await onSave(payload);
      } else {
        const payload: SemesterCreate = {
          name: values.name.trim(),
          academic_year: values.academic_year.trim(),
          term_no: values.term_no,
          start_date: optionalDate(values.start_date),
          end_date: optionalDate(values.end_date),
          note: values.note?.trim() || undefined,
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
      title={editing ? '编辑学期' : '新建学期'}
      onCancel={() => {
        if (!submitting) onCancel();
      }}
      footer={null}
      width={580}
      maskClosable={!submitting}
      closable={!submitting}
    >
      <Form<SemesterFormValues>
        form={form}
        layout="vertical"
        requiredMark="optional"
        className={classes.form}
        onFinish={(values) => void handleFinish(values)}
        disabled={submitting}
      >
        {editing && (
          <p className={classes.hint}>
            按 OpenAPI 的 SemesterUpdate
            契约，学年与学期序号创建后不可修改，仅可编辑名称、日期与备注。
          </p>
        )}
        <Form.Item
          label="学期名称"
          name="name"
          rules={[
            { required: true, whitespace: true, message: '请输入学期名称' },
            { max: 100, message: '学期名称不超过 100 个字符' },
          ]}
        >
          <Input placeholder="例如：2024-2025学年第一学期" maxLength={100} showCount autoFocus />
        </Form.Item>

        <div className={classes.gridTwo}>
          <Form.Item
            label="学年"
            name="academic_year"
            rules={[
              { required: true, whitespace: true, message: '请输入学年，例如 2024-2025' },
              { pattern: /^\d{4}-\d{4}$/, message: '学年格式应为 YYYY-YYYY，例如 2024-2025' },
              {
                validator: (_, value: unknown) => {
                  if (typeof value !== 'string' || !/^\d{4}-\d{4}$/.test(value))
                    return Promise.resolve();
                  const [start, end] = value.split('-').map(Number);
                  if (start !== undefined && end !== undefined && end <= start) {
                    return Promise.reject(new Error('结束学年应晚于开始学年'));
                  }
                  return Promise.resolve();
                },
              },
            ]}
          >
            <Input placeholder="2024-2025" maxLength={9} disabled={editing} />
          </Form.Item>

          <Form.Item
            label="学期类型"
            name="term_no"
            rules={[{ required: true, message: '请选择学期类型' }]}
          >
            <Select
              disabled={editing}
              options={([1, 2, 3] as TermNo[]).map((value) => ({
                value,
                label: TERM_NO_LABEL[value],
              }))}
            />
          </Form.Item>
        </div>

        <div className={classes.gridTwo}>
          <Form.Item
            label="开始日期"
            name="start_date"
            rules={[{ pattern: /^\d{4}-\d{2}-\d{2}$/, message: '请选择合法的开始日期' }]}
          >
            <Input type="date" />
          </Form.Item>
          <Form.Item
            label="结束日期"
            name="end_date"
            dependencies={['start_date']}
            rules={[
              { pattern: /^\d{4}-\d{2}-\d{2}$/, message: '请选择合法的结束日期' },
              ({ getFieldValue }) => ({
                validator: (_, value: unknown) => {
                  const start = getFieldValue('start_date') as string | undefined;
                  if (start && typeof value === 'string' && value && value < start) {
                    return Promise.reject(new Error('结束日期不能早于开始日期'));
                  }
                  return Promise.resolve();
                },
              }),
            ]}
          >
            <Input type="date" />
          </Form.Item>
        </div>

        <Form.Item
          label="备注"
          name="note"
          rules={[{ max: 500, message: '备注不超过 500 个字符' }]}
        >
          <Input.TextArea
            rows={3}
            maxLength={500}
            showCount
            placeholder="可选：记录这一学期的学习重点"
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
            {editing ? '保存修改' : '创建学期'}
          </Button>
        </div>
      </Form>
    </Modal>
  );
}
