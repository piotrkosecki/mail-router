variable "kubeconfig" {
  type    = string
  default = "~/.kube/config"
}

variable "context" {
  type        = string
  description = "Explicit kubeconfig context for the target cluster."
  validation {
    condition     = length(trimspace(var.context)) > 0
    error_message = "Choose a Kubernetes context explicitly."
  }
}

variable "namespace" {
  type        = string
  description = "Existing namespace containing the application secrets."
  default     = "mail-router"
}

variable "image" {
  type        = string
  description = "Published API and worker image pinned by digest."
  validation {
    condition     = can(regex("^.+@sha256:[a-f0-9]{64}$", var.image))
    error_message = "Use an immutable image reference ending in @sha256:<digest>."
  }
}

variable "api_replicas" {
  type    = number
  default = 2
  validation {
    condition     = var.api_replicas >= 2 && floor(var.api_replicas) == var.api_replicas
    error_message = "The API disruption budget requires two or more replicas."
  }
}

variable "worker_replicas" {
  type    = number
  default = 1
  validation {
    condition     = var.worker_replicas >= 1 && floor(var.worker_replicas) == var.worker_replicas
    error_message = "Set a positive integer matching inference capacity."
  }
}
