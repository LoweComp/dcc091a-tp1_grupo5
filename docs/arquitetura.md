# Arquitetura da Infraestrutura, Rede e Observabilidade — TP3 (DCC091A)

## 1. Visão Geral da Topologia Multi-VM

A plataforma integra 4 máquinas virtuais Ubuntu 22.04 LTS provisionadas via **Vagrant** e configuradas de forma idempotente via **Ansible**, combinando proxy reverso em alta disponibilidade (Nginx + Keepalived), esteira local de CI/CD (GitLab Runner + Registry privado), cluster Kubernetes (**K3s**), stack completa de telemetria e banco de dados **PostgreSQL** persistente.

| Identificador | Hostname | IP Host-Only (`enp0s8`) | Recursos | Papéis e Serviços Implantados |
| :--- | :--- | :--- | :--- | :--- |
| **VM 1** | `bastion` | `192.168.56.10` | 1 vCPU, 1.5 GB RAM | Control Node Ansible, Nginx HA (Keepalived `MASTER`), GitLab Runner privado, Container Registry (`192.168.56.10:5000` / `registry.local:5000`) |
| **VM 2** | `k3s-server` *(k3s-master)* | `192.168.56.20` | 2 vCPUs, 2.0 GB RAM | K3s Control Plane, CoreDNS, Traefik Ingress, OpenTelemetry Collector (`4317`/`4318`/`8889`), Prometheus (`9090`), Loki (`3100`), `node-exporter` |
| **VM 3** | `k3s-worker` | `192.168.56.30` | 2 vCPUs, 2.0 GB RAM | K3s Worker Node, Pods `backend-api` (`namespace: default`), Promtail (`DaemonSet`), Grafana Tempo (`3200`), `kube-state-metrics` (`8080`), `node-exporter`, Grafana (`NodePort 30300`) |
| **VM 4** | `auxiliary` | `192.168.56.40` | 1 vCPU, 1.5 GB RAM | Nginx HA (Keepalived `BACKUP`), PostgreSQL persistente montado em `/var/lib/dados_persistentes` |

---

## 2. Diagrama de Rede e Fluxo de Dados

```text
                        [ Cliente / Testes de Carga / Game Day ]
                                           |
                                           v
                         VIP Flutuante: 192.168.56.254:80
                          (VRRP / Keepalived — Failover < 3s)
                           /                               \
            (MASTER - Pri 100)                     (BACKUP - Pri 90)
                         /                                   \
                        v                                     v
         +-----------------------------+       +-----------------------------+
         |  VM 1: bastion              |       |  VM 4: auxiliary            |
         |  192.168.56.10              |       |  192.168.56.40              |
         |  - Nginx Reverse Proxy      |       |  - Nginx Reverse Proxy      |
         |    (injeta W3C traceparent) |       |    (injeta W3C traceparent) |
         |  - GitLab Runner (CI/CD)    |       |  - PostgreSQL 15            |
         |  - Registry Local (:5000)   |       |    /var/lib/dados_persistentes
         +-----------------------------+       +-----------------------------+
                        \                                     ^
                         \  HTTP + traceparent (NodePort 30080)| SQL (TCP 5432)
                          v                                   |
         +----------------------------------------------------+--------------+
         |                     Cluster Kubernetes (K3s)                      |
         |                                                                   |
         |  [ Namespace: default ]                                           |
         |   +-----------------------------------------------------------+   |
         |   | backend-deployment (2+ réplicas, HPA, probes, non-root)   |   |
         |   |  - Expõe /metrics (HTTP 80)                               |   |
         |   |  - Emite logs JSON estruturados em stdout                 |   |
         |   |  - Exporta traces OTLP HTTP (/v1/traces)                  |   |
         |   +-----------------------------------------------------------+   |
         |          |                      |                      |          |
         |   scrape /metrics         stdout/stderr          OTLP HTTP (:4318)|
         |          v                      v                      v          |
         |  [ Namespace: telemetry ]                                         |
         |   +--------------+      +---------------+      +---------------+  |
         |   |  Prometheus  |      |   Promtail    |      | OTel Collector|  |
         |   |   (:9090)    |      | (DaemonSet)   |      | (:4317/:4318) |  |
         |   |  [PVC 2Gi]   |      +---------------+      +---------------+  |
         |   +--------------+              |                      |          |
         |          |                      v                      v          |
         |          |              +---------------+      +---------------+  |
         |          |              |  Grafana Loki |      | Grafana Tempo |  |
         |          |              |    (:3100)    |      |    (:3200)    |  |
         |          |              |   [PVC 2Gi]   |      +---------------+  |
         |          |              +---------------+              |          |
         |          +----------------------+----------------------+          |
         |                                 v                                 |
         |                   +---------------------------+                   |
         |                   | Grafana (NodePort 30300)  |                   |
         |                   | Dashboard RED & SRE       |                   |
         |                   +---------------------------+                   |
         +-------------------------------------------------------------------+

