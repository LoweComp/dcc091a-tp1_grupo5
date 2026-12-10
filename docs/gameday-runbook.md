# Cola Rápida — Game Day (TP3 DCC091A)

## 0. Setup Inicial (Apresentação — 5 Minutos)

1. **Abrir túnel do Grafana (deixar rodando em uma aba):**
~~~bash
ssh -i .vagrant/machines/bastion/virtualbox/private_key -o StrictHostKeyChecking=no -N -L 30300:192.168.56.20:30300 vagrant@192.168.56.10
~~~
   - Navegador: `http://localhost:30300` (`admin` / `admin`) -> **Dashboards > DCC091A - TP3 > TP3 DCC091A - Observabilidade RED & SRE (SLI/SLO)**.

2. **Validar VIP (`192.168.56.254`) e cluster saudável:**
~~~bash
curl -i http://192.168.56.254/api/info && curl -i http://192.168.56.254/api/v1/dados
vagrant ssh bastion -c "kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml get nodes,pods -A"
~~~

---

## Cenário A — Queda de Nó Worker ou Exclusão de Pods
- **Onde olhar:** Dashboard principal (alerta `BackendPodDown` se `< 2` réplicas) + terminal mostrando o `ReplicaSet` recriando os pods.
- **Comando de correção:**
~~~bash
vagrant ssh k3s-worker -c "sudo systemctl restart k3s-agent"
vagrant ssh bastion -c "kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml get nodes,pods -n default -o wide"
~~~

---

## Cenário B — Latência (`tc`) ou Erro no Banco (VM 4)
- **Onde olhar:** Dashboard (`p95 > 200ms` / alerta `LatencySLOBreach`) -> **Explore > Tempo** -> abrir trace de `GET /api/v1/dados` e apontar o span **`postgres.query.dados`** concentrando a latência (isolando a VM 4 `192.168.56.40`).
- **Comando de correção:**
~~~bash
vagrant ssh auxiliary -c "sudo tc qdisc del dev enp0s8 root 2>/dev/null || true; sudo chmod 755 /var/lib/dados_persistentes && sudo chown -R postgres:postgres /var/lib/dados_persistentes && sudo chmod 700 /var/lib/dados_persistentes/pgdata && sudo systemctl restart postgresql"
~~~

---

## Cenário C — Corrupção de Credenciais no Secret
- **Onde olhar:** Queda no `SLI Disponibilidade` (`HighErrorBudgetBurn`) + painel **Logs Centralizados JSON (Loki)** filtrando `{namespace="default"} |= "500"` com erro de autenticação no PostgreSQL.
- **Comando de correção:**
~~~bash
sops -d k8s/secrets/secret.enc.yaml | vagrant ssh bastion -c "K='kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml'; \$K apply -f - && \$K rollout restart deployment/backend-deployment -n default && \$K rollout status deployment/backend-deployment -n default --timeout=60s"
~~~

---

## Cenário D — Saturação de Carga (`ab` / `k6`) e Error Budget
- **Onde olhar:** Dashboard RED (pico em `Rate`, subida de `p95/p99` e consumo do gauge `Error Budget Restante`) + terminal mostrando o escalonamento do **HPA**.
- **Comando de acompanhamento:**
~~~bash
vagrant ssh bastion -c "kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml get hpa,pods -n default -o wide"
~~~

---

## Cenário E — Failover do Proxy HA (Keepalived VM 1 -> VM 4)
- **Onde olhar:** `SLI Disponibilidade` estável sem perda de requisições + terminal comprovando o VIP `192.168.56.254` ativo na interface `enp0s8` da VM 4 (`auxiliary`).
- **Comando de validação e correção:**
~~~bash
vagrant ssh auxiliary -c "ip -4 addr show enp0s8 | grep 192.168.56.254"
vagrant ssh bastion -c "sudo systemctl restart nginx keepalived"
~~~

---

## Teste de Persistência (`suspend` / `resume`)
- **Comando de teste (VM 4 `auxiliary` ou cluster inteiro):**
~~~bash
vagrant suspend auxiliary && vagrant resume auxiliary
curl -i http://192.168.56.254/api/v1/dados
vagrant ssh auxiliary -c "ls -lh /var/lib/dados_persistentes/pgdata/PG_VERSION"
~~~
