locals {
  workloads = {
    api    = var.api_replicas
    worker = var.worker_replicas
  }
  labels = {
    for role, count in local.workloads : role => {
      "app.kubernetes.io/name"      = "mail-router"
      "app.kubernetes.io/component" = role
    }
  }
}

resource "kubernetes_deployment_v1" "router" {
  for_each = local.workloads
  metadata {
    name      = "mail-router-${each.key}"
    namespace = var.namespace
    labels    = local.labels[each.key]
  }

  spec {
    replicas = each.value
    selector {
      match_labels = local.labels[each.key]
    }
    strategy {
      type = "RollingUpdate"
      rolling_update {
        max_unavailable = "0"
        max_surge       = "1"
      }
    }
    template {
      metadata {
        labels = local.labels[each.key]
      }
      spec {
        automount_service_account_token  = false
        termination_grace_period_seconds = 330
        security_context {
          run_as_non_root = true
          run_as_user     = 10001
          run_as_group    = 10001
          fs_group        = 10001
          seccomp_profile {
            type = "RuntimeDefault"
          }
        }
        container {
          name    = each.key
          image   = var.image
          command = each.key == "worker" ? ["python", "-m", "mail_router.worker"] : null
          security_context {
            allow_privilege_escalation = false
            read_only_root_filesystem  = true
            capabilities {
              drop = ["ALL"]
            }
          }
          env {
            name  = "REQUIRE_API_KEY"
            value = each.key == "api" ? "true" : "false"
          }
          env_from {
            secret_ref {
              name = "mail-router-${each.key}"
            }
          }
          resources {
            requests = { cpu = "100m", memory = "192Mi" }
            limits   = { cpu = "1", memory = "512Mi" }
          }
          volume_mount {
            name       = "tmp"
            mount_path = "/tmp"
          }
          readiness_probe {
            exec {
              command = ["python", "-m", "mail_router.health", each.key]
            }
            timeout_seconds = 5
            period_seconds  = 10
          }
          liveness_probe {
            dynamic "http_get" {
              for_each = each.key == "api" ? [1] : []
              content {
                path = "/health/live"
                port = 8000
              }
            }
            dynamic "exec" {
              for_each = each.key == "worker" ? [1] : []
              content {
                command = ["python", "-m", "mail_router.health", "worker"]
              }
            }
            timeout_seconds       = 5
            period_seconds        = 15
            initial_delay_seconds = 20
          }
        }
        volume {
          name = "tmp"
          empty_dir {
            size_limit = "64Mi"
          }
        }
      }
    }
  }
}

resource "kubernetes_service_v1" "api" {
  metadata {
    name      = "mail-router"
    namespace = var.namespace
  }
  spec {
    type     = "ClusterIP"
    selector = local.labels.api
    port {
      name        = "http"
      port        = 80
      target_port = 8000
    }
  }
}

resource "kubernetes_pod_disruption_budget_v1" "api" {
  metadata {
    name      = "mail-router-api"
    namespace = var.namespace
  }
  spec {
    min_available = "1"
    selector {
      match_labels = local.labels.api
    }
  }
}

output "internal_url" {
  value = "http://${kubernetes_service_v1.api.metadata[0].name}.${var.namespace}.svc"
}
