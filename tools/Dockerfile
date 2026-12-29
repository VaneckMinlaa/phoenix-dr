# Boîte à outils de phoenix-dr : tous les outils du projet, aux versions figées.
# Le poste n'a besoin que de Docker. Les charts et manifestes sont embarqués :
# une reprise ne dépend donc ni de GitHub ni d'un dépôt de charts.
FROM python:3.14-slim-trixie

ARG DOCKER_VERSION=29.9.2
ARG K3D_VERSION=5.9.0
ARG K3D_SHA256=06d8f25bc3a971c4eb29e0ff08429b180402db0f4dec838c9eac427e296800a0
ARG KUBECTL_VERSION=1.35.12
ARG KUBECTL_SHA256=8f92535a14b567adbda5b48f8192105ad42f53027d9b5f9edb869451809917e6
ARG HELM_VERSION=4.3.3
ARG HELM_SHA256=6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656
ARG TERRAFORM_VERSION=1.17.3
ARG TERRAFORM_SHA256=c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510
ARG VELERO_VERSION=1.18.2
ARG VELERO_SHA256=a4e273de70ea2d9555fee7568742ae175fc8746fdb464139edb428cc3abd9705
ARG GITLEAKS_VERSION=8.30.1
ARG GITLEAKS_SHA256=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb

ARG CERT_MANAGER_CHART=v1.22.0
ARG CNPG_CHART=0.30.0
ARG VELERO_CHART=12.2.6
ARG BARMAN_PLUGIN_VERSION=0.16.0
ARG BARMAN_PLUGIN_SHA256=aee614683892dd4b44ff9f7afaca55254f1c28de17abbaa0552bf2e1228f7155

SHELL ["/bin/bash", "-euo", "pipefail", "-c"]

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git openssl openssh-client unzip \
 && rm -rf /var/lib/apt/lists/*

# Chaque binaire est vérifié par sa somme de contrôle officielle.
# Le client Docker n'en publie pas : il est téléchargé en HTTPS depuis docker.com.
RUN cd /tmp \
 && get() { curl -fsSL --retry 3 -o "$1" "$2"; } \
 && get k3d "https://github.com/k3d-io/k3d/releases/download/v${K3D_VERSION}/k3d-linux-amd64" & \
    cd /tmp && curl -fsSL --retry 3 -o kubectl "https://dl.k8s.io/release/v${KUBECTL_VERSION}/bin/linux/amd64/kubectl" & \
    cd /tmp && curl -fsSL --retry 3 -o helm.tgz "https://get.helm.sh/helm-v${HELM_VERSION}-linux-amd64.tar.gz" & \
    cd /tmp && curl -fsSL --retry 3 -o terraform.zip "https://releases.hashicorp.com/terraform/${TERRAFORM_VERSION}/terraform_${TERRAFORM_VERSION}_linux_amd64.zip" & \
    cd /tmp && curl -fsSL --retry 3 -o velero.tgz "https://github.com/vmware-tanzu/velero/releases/download/v${VELERO_VERSION}/velero-v${VELERO_VERSION}-linux-amd64.tar.gz" & \
    cd /tmp && curl -fsSL --retry 3 -o gitleaks.tgz "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" & \
    cd /tmp && curl -fsSL --retry 3 -o docker.tgz "https://download.docker.com/linux/static/stable/x86_64/docker-${DOCKER_VERSION}.tgz" & \
    wait \
 && cd /tmp \
 && printf '%s  %s\n' \
      "$K3D_SHA256" k3d "$KUBECTL_SHA256" kubectl "$HELM_SHA256" helm.tgz \
      "$TERRAFORM_SHA256" terraform.zip "$VELERO_SHA256" velero.tgz \
      "$GITLEAKS_SHA256" gitleaks.tgz | sha256sum -c - \
 && install -m 0755 k3d kubectl /usr/local/bin/ \
 && tar xzf helm.tgz --strip-components=1 -C /usr/local/bin linux-amd64/helm \
 && unzip -q terraform.zip terraform -d /usr/local/bin \
 && tar xzf velero.tgz --strip-components=1 -C /usr/local/bin "velero-v${VELERO_VERSION}-linux-amd64/velero" \
 && tar xzf gitleaks.tgz -C /usr/local/bin gitleaks \
 && tar xzf docker.tgz --strip-components=1 -C /usr/local/bin docker/docker \
 && rm -rf /tmp/*

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

RUN mkdir -p /opt/phoenix/charts /opt/phoenix/manifests && cd /opt/phoenix/charts \
 && helm pull cert-manager --repo https://charts.jetstack.io --version "$CERT_MANAGER_CHART" \
 && helm pull cloudnative-pg --repo https://cloudnative-pg.github.io/charts --version "$CNPG_CHART" \
 && helm pull velero --repo https://vmware-tanzu.github.io/helm-charts --version "$VELERO_CHART" \
 && mv cert-manager-*.tgz cert-manager.tgz && mv cloudnative-pg-*.tgz cloudnative-pg.tgz && mv velero-*.tgz velero.tgz \
 && cd ../manifests \
 && curl -fsSL --retry 3 -o barman-plugin.yaml "https://github.com/cloudnative-pg/plugin-barman-cloud/releases/download/v${BARMAN_PLUGIN_VERSION}/manifest.yaml" \
 && echo "$BARMAN_PLUGIN_SHA256  barman-plugin.yaml" | sha256sum -c -

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/work/src \
    ANSIBLE_CONFIG=/work/ansible/ansible.cfg \
    TF_PLUGIN_CACHE_DIR=/var/cache/terraform

RUN mkdir -p /var/cache/terraform && git config --system --add safe.directory /work

WORKDIR /work
ENTRYPOINT ["python", "-m", "phoenix_dr"]
