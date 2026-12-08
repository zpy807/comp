import { get, post } from "../../utils/request";

export interface EvaluationTask {
  id: string;
  tenant_id: number;
  dataset_id: string;
  start_time: string;
  status: number; // 0 Pending / 1 Running / 2 Success / 3 Failed
  err_msg?: string;
  total?: number;
  finished?: number;
}

export interface RetrievalMetrics {
  precision: number;
  recall: number;
  ndcg3: number;
  ndcg10: number;
  mrr: number;
  map: number;
}

export interface GenerationMetrics {
  bleu1: number;
  bleu2: number;
  bleu4: number;
  rouge1: number;
  rouge2: number;
  rougel: number;
}

export interface EvaluationDetail {
  task: EvaluationTask;
  params: Record<string, any>;
  metric?: {
    retrieval_metrics: RetrievalMetrics;
    generation_metrics: GenerationMetrics;
  };
}

export interface EvaluationRequest {
  dataset_id?: string;
  knowledge_base_id?: string;
  chat_id?: string;
  rerank_id?: string;
}

/** 创建评估任务（立即返回 Pending/Running 详情） */
export function createEvaluation(data: EvaluationRequest) {
  return post<EvaluationDetail>("/api/v1/evaluation", data);
}

/** 按 task_id 查询评估进度与指标 */
export function getEvaluationResult(taskId: string) {
  return get<EvaluationDetail>("/api/v1/evaluation", {
    params: { task_id: taskId },
  });
}
