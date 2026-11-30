output "application_fqdn" {
  description = "Nom d'hôte de l'application."
  value       = azurerm_container_app.main.ingress[0].fqdn
}

output "database_fqdn" {
  description = "Nom d'hôte du serveur PostgreSQL."
  value       = azurerm_postgresql_flexible_server.main.fqdn
}
