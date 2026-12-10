# Definição Formal de SLIs, SLOs, Error Budget e Alertas SRE — TP3

## 1. Indicadores de Nível de Serviço (SLIs)

Os SLIs da `backend-api` são calculados continuamente pelo **Prometheus** a partir das métricas instrumentadas na aplicação (`http_requests_total`, `http_requests_errors_total` e `http_request_duration_seconds_bucket`) e pré-agregados via *recording rules* em `k8s/telemetry/prometheus-rules.yaml`.

### 1.1 SLI de Disponibilidade
Proporção de requisições HTTP válidas respondidas sem erro interno de servidor (`Status < 500`) em relação ao total de requisições recebidas:

$$\text{SLI}_{\text{disponibilidade}} = \left( \frac{\text{Total de Requisições} - \text{Requisições HTTP 5xx}}{\text{Total de Requisições}} \right) \times 100$$

- **Recording Rule (`job:sli_availability:percent`):**
~~~promql
100 * (1 - ((sum(increase(http_requests_errors_total[1h])) or sum(increase(http_requests_total{status=~"5.."}[1h])) or sum(increase(http_requests_total{status_code=~"5.."}[1h])) or vector(0)) / clamp_min(sum(increase(http_requests_total[1h])), 1)))
~~~

### 1.2 SLI de Latência (Percentil p95)
Tempo de resposta abaixo do qual 95% das requisições HTTP são atendidas:

- **Recording Rule (`job:http_latency_p95:ms`):**
~~~promql
(histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[1m])) by (le)) * 1000) or vector(0)
~~~

---

## 2. Objetivos de Nível de Serviço (SLOs) e Error Budget

| Indicador | Objetivo (SLO) | Tolerância / Error Budget | Janela de Avaliação |
| :--- | :--- | :--- | :--- |
| **Disponibilidade** | **$\ge 99,5\%$** | **$0,5\%$** das requisições podem falhar (`5xx`) | Período letivo / janela móvel de 1h |
| **Latência (p95)** | **$< 200\text{ ms}$** | Máximo de $5\%$ das requisições acima de $200\text{ ms}$ | Janela móvel de 1m (`rate[1m]`) |

### Cálculo do Error Budget Restante

$$\text{Error Budget Restante (\%)} = \max\left(0,\; \min\left(100,\; \left(1 - \frac{\text{Taxa de Erro Observada}}{0,005}\right) \times 100\right)\right)$$

- **Recording Rule (`job:error_budget_remaining:percent`):**
~~~promql
clamp_min(clamp_max((1 - (((sum(increase(http_requests_errors_total[1h])) or sum(increase(http_requests_total{status=~"5.."}[1h])) or sum(increase(http_requests_total{status_code=~"5.."}[1h])) or vector(0)) / clamp_min(sum(increase(http_requests_total[1h])), 1)) / 0.005)) * 100, 100), 0)
~~~

---

## 3. Métricas do Método RED e Regras de Alerta (`tp3_sre_alerts`)

1. **Rate:** `job:http_requests:rate1m` (`req/s`).
2. **Errors:** `job:http_errors:rate1m` e taxa percentual de respostas HTTP `5xx`.
3. **Duration:** Percentis **p50**, **p95** e **p99** em milissegundos.

| Alerta | Expressão PromQL | Duração (`for`) | Severidade | Ação Operacional |
| :--- | :--- | :--- | :--- | :--- |
| `HighErrorBudgetBurn` | `job:error_budget_remaining:percent < 50` | `30s` | `critical` | Investigar erros 5xx no Loki e avaliar rollback/rotação de credenciais |
| `LatencySLOBreach` | `job:http_latency_p95:ms > 200` | `30s` | `warning` | Inspecionar spans no Grafana Tempo para isolar gargalo entre API e PostgreSQL |
| `BackendPodDown` | `kube_deployment_status_replicas_available{deployment="backend-deployment"} < 2` | `15s` | `critical` | Verificar saúde dos nós K3s, eventos de agendamento e HPA |
