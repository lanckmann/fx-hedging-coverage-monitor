variable "subscription_id" {
  description = "Identifiant de l'abonnement Azure."
  type        = string
}

variable "environment" {
  description = "Nom court de l'environnement, repris dans le nom des ressources."
  type        = string

  validation {
    condition     = contains(["dev", "test", "prod"], var.environment)
    error_message = "L'environnement doit être dev, test ou prod."
  }
}

variable "location" {
  description = "Région Azure."
  type        = string
  default     = "canadacentral"
}

variable "image" {
  description = "Image de conteneur à déployer, étiquette comprise."
  type        = string
}

variable "base_currency" {
  description = "Devise dans laquelle les montants ouverts sont valorisés."
  type        = string
  default     = "CAD"
}

variable "public_ingress" {
  description = "Expose l'application sur Internet. L'application n'a pas d'authentification : laisser à false hors démonstration."
  type        = bool
  default     = false
}
