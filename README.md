# TP3 - DCC091A: Plataforma Distribuída Automatizada, Observável e Resiliente

**GRUPO:** JOÃO VICTOR DIAS & LEANDRO ALVARES

---

## 🏗️ 1. Topologia do Laboratório e Arquitetura de Rede

O ambiente é composto por **4 Máquinas Virtuais Ubuntu 22.04 LTS** provisionadas via **Vagrant** e configuradas via **Ansible**, interconectadas por uma rede Host-Only privada (`192.168.56.0/24`) com Endereço IP Virtual Flutuante (VIP) gerenciado por **Keepalived (VRRP)**.

| Máquina Virtual | Papel no Cluster (TP3) | IP Estático (`enp0s8`) | Recursos (vCPU / RAM) |
| :--- | :--- | :--- | :--- |
| **VM 1 (`bastion`)** | Control Node Ansible, Keepalived `MASTER` & Nginx HA (W3C `traceparent`), GitLab Runner local e Container Registry (`192.168.56.10:5000`) | `192.168.56.10` | 1 vCPU / 1.5 GB |
| **VM 2 (`k3s-server`)** | K3s Control Plane (`k3s-master`), CoreDNS, OpenTelemetry Collector (`4317`/`4318`), Prometheus Server (`9090`) e Loki (`3100`) | `192.168.56.20` | 2 vCPU / 2.0 GB |
| **VM 3 (`k3s-worker`)** | K3s Worker Node (`backend-api` em `default`), Promtail (`DaemonSet`), Grafana Tempo (`3200`) e Grafana (`NodePort 30300`) | `192.168.56.30` | 2 vCPU / 2.0 GB |
| **VM 4 (`auxiliary`)** | Keepalived `BACKUP` & Nginx HA, Banco de Dados **PostgreSQL** persistente montado em `/var/lib/dados_persistentes` | `192.168.56.40` | 1 vCPU / 1.5 GB |

* **IP Virtual Flutuante (VIP):** `192.168.56.254` (Failover automático VRRP $< 3\text{s}$ entre `bastion` e `auxiliary`).

---

## 🛠️ 2. Fases de Implementação e Tecnologias

### Fase I: Esteira de Automação de CI/CD Local (Unidade 7)
* **GitLab Runner & Registry Privado (`bastion`):** Runner registrado localmente com acesso ao Docker e `kubectl`, publicando imagens no registry privado `192.168.56.10:5000` (`registry.local:5000`), configurado como inseguro/confiável em `registries.yaml` no `containerd` dos nós K3s.
* **Pipeline Declarativa (`.gitlab-ci.yml`) em 4 Estágios:**
  1. `lint-and-test`: Análise estática, validação de manifestos YAML e testes unitários (`pytest`).
  2. `build-image`: Build Docker multi-stage com tags `latest` e `$CI_COMMIT_SHORT_SHA` e push para o registry local.
  3. `security-scan`: Varredura de vulnerabilidades (`CRITICAL`, `HIGH`) com Trivy e geração de relatório como artefato.
  4. `deploy-k3s`: Atualização da tag no manifesto e deploy declarativo com `kubectl apply` + `kubectl rollout status`.

### Fase II: Observabilidade e Telemetria Distribuída (Unidade 8)
* **Métricas (Método RED):** Aplicação instrumentada enviando métricas via OpenTelemetry e `/metrics` para o **Prometheus**, exibindo **Rate** (`req/s`), **Errors** (`% HTTP 5xx`) e **Duration** (percentis `p50`, `p95`, `p99`).
* **Logs Centralizados:** Logs estruturados em JSON emitidos em `stdout` (`timestamp`, `level`, `service`, `trace_id`, `status`, `duration_ms`), coletados pelo **Promtail** (`DaemonSet`) e indexados no **Loki**.
* **Tracing Distribuído Ponta a Ponta:** Proxy Nginx injeta cabeçalho W3C `traceparent`, propagado pela `backend-api` até as consultas no PostgreSQL (VM 4) e visualizado em árvore de spans no **Grafana Tempo**.

### Fase III: Confiabilidade SRE, Segurança e Persistência (Unidade 9)
* **SLIs, SLOs e Error Budget:** Disponibilidade alvo $\ge 99,5\%$ (Error Budget de $0,5\%$) e latência `p95 < 200ms`, monitorados em tempo real no Grafana com *recording rules* e alertas (`HighErrorBudgetBurn`, `LatencySLOBreach`, `BackendPodDown`).
* **Hardening & Segredos:** Credenciais gerenciadas via `Kubernetes Secrets` criptografados com **SOPS** (`k8s/secrets/secret.enc.yaml`); Pods executando com `runAsNonRoot: true`, `readOnlyRootFilesystem: true` (volume `emptyDir` em `/tmp`), `HorizontalPodAutoscaler` e sondas `startupProbe`, `readinessProbe` e `livenessProbe`.
* **Persistência Não Destrutiva:** PostgreSQL gravado em `/var/lib/dados_persistentes` na VM 4 e séries/logs respaldados por PVCs (`prometheus-pvc` e `loki-pvc`), tolerantes a `vagrant suspend` / `resume`.

---

## 🚀 3. Como Subir e Provisionar o Ambiente

1. **Subir as 4 Máquinas Virtuais:**
~~~bash
vagrant up
~~~

2. **Executar o Playbook Ansible (Configuração Base, Nginx HA, PostgreSQL, K3s e GitLab Runner):**
~~~bash
vagrant ssh bastion -c "ansible-playbook -i /vagrant/ansible/inventory/hosts.yml /vagrant/ansible/site.yml"
~~~

3. **Aplicar Segredos (SOPS), Stack de Telemetria e Aplicação no K3s:**
~~~bash
sops -d k8s/secrets/secret.enc.yaml | vagrant ssh bastion -c "kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml apply -f -"

vagrant ssh bastion -c '
  K="kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml"
  $K apply -f /vagrant/k8s/telemetry/prometheus-rules.yaml
  $K create configmap grafana-dashboards -n telemetry --from-file=/vagrant/k8s/telemetry/dashboards/ --dry-run=client -o yaml | $K apply -f -
  $K apply -f /vagrant/k8s/telemetry/observability-stack.yaml
  $K apply -f /vagrant/k8s/base/
  $K rollout status deployment/backend-deployment -n default --timeout=60s
'
~~~

---

## 🧪 4. Apresentação

### Esteira de CI/CD e o Registry Privado
1. **Validar GitLab Runner ativo e imagens no Registry local (`192.168.56.10:5000`):**
~~~bash
vagrant ssh bastion -c "sudo gitlab-runner status && curl -s http://192.168.56.10:5000/v2/_catalog"
~~~
2. **Disparar uma execução completa da pipeline (`lint-and-test` -> `build-image` -> `security-scan` -> `deploy-k3s`):**
~~~bash
git commit --allow-empty -m "ci: dispara pipeline de demonstracao TP3"
git push gitlab main
~~~
3. **Confirmar a tag do commit implantada no cluster K3s:**
~~~bash
vagrant ssh bastion -c "kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml get deployment backend-deployment -n default -o wide"
~~~

### Validar Tráfego pelo IP Virtual Flutuante (`192.168.56.254`)
1. **Conferir o VIP alocado no Keepalived Master (`bastion`) e testar os endpoints da API:**
~~~bash
vagrant ssh bastion -c "ip -4 addr show enp0s8 | grep 192.168.56.254"
curl -i http://192.168.56.254/api/info
curl -i http://192.168.56.254/api/v1/dados
~~~
2. **Gerar fluxo contínuo de requisições pelo VIP para alimentar métricas, logs e traces:**
~~~bash
for i in $(seq 1 15); do
  curl -s http://192.168.56.254/api/info >/dev/null
  curl -s http://192.168.56.254/api/v1/dados >/dev/null
done
~~~

### Exibir Dashboards no Grafana em Estado Saudável
1. **Verificar saúde de todos os nós e pods (aplicação + stack `telemetry`):**
~~~bash
vagrant ssh bastion -c "kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml get nodes,pods -A"
~~~
2. **Abrir o túnel SSH para o Grafana (deixar ativo em uma aba do terminal):**
~~~bash
ssh -i .vagrant/machines/bastion/virtualbox/private_key -o StrictHostKeyChecking=no -N -L 30300:192.168.56.20:30300 vagrant@192.168.56.10
~~~
3. **Acessar no navegador (`http://localhost:30300`)**
   * **Dashboards > DCC091A - TP3 > TP3 DCC091A - Observabilidade RED & SRE (SLI/SLO):**
   * **Explore > Tempo:** Exibir árvore de spans de `GET /api/v1/dados` propagando o contexto até `postgres.query.dados`.
   * **Alerting > Alert rules:** Exibir as regras `HighErrorBudgetBurn`, `LatencySLOBreach` e `BackendPodDown` ativas em estado `Normal`.

---

## 📂 6. Estrutura de Arquivos do Repositório

* `.gitlab-ci.yml`: Pipeline declarativa de CI/CD com os 4 estágios obrigatórios.
* `README.md`: Documentação principal, arquitetura e guia de apresentação.
* `VagrantFile`: Provisionamento das 4 VMs Ubuntu 22.04 LTS e volume persistente.
* `ansible/`: Playbook principal (`site.yml`), inventário (`inventory/hosts.yml`) e *roles* (`common`, `proxy_ha`, `postgres_db`, `k3s_server`, `k3s_agent`, `cicd_runner`).
* `app/` & `tests/`: Código-fonte da API instrumentada (`FastAPI`), `Dockerfile` multi-stage e testes unitários.
* `k8s/`:
  * `base/`: Manifestos da aplicação (`deployment.yaml`, `service.yaml`, `hpa.yaml`).
  * `secrets/`: Template de `Secret` criptografado com SOPS (`secret.enc.yaml`).
  * `telemetry/`: Stack de observabilidade (`observability-stack.yaml`), regras SRE (`prometheus-rules.yaml`) e dashboards JSON (`dashboards/`).
* `docs/`: Documentação técnica do TP3 (`arquitetura.md`, `slo-definition.md`, `gameday-runbook.md`) e relatórios de validação.
