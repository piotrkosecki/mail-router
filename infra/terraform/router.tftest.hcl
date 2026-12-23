mock_provider "kubernetes" {}

variables {
  context = "offline"
  image   = "registry.example.com/mail-router@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
}

run "safe_defaults" {
  command = plan
  assert {
    condition     = length(kubernetes_deployment_v1.router) == 2 && kubernetes_service_v1.api.spec[0].type == "ClusterIP"
    error_message = "Expected separate workloads and an internal service."
  }
  assert {
    condition     = alltrue([for deployment in kubernetes_deployment_v1.router : deployment.spec[0].template[0].spec[0].container[0].security_context[0].read_only_root_filesystem])
    error_message = "The application filesystem must be read only."
  }
}

run "reject_mutable_image" {
  command = plan
  variables {
    image = "registry.example.com/mail-router:latest"
  }
  expect_failures = [var.image]
}
