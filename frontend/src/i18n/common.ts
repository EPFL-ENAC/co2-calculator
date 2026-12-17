import { MODULES } from '@/constant/modules';

export default {
  validation_must_be_at_least: {
    en: 'Must be at least {min}',
    fr: 'Doit être au moins {min}',
  },
  validation_must_be_at_most: {
    en: 'Must be at most {max}',
    fr: 'Doit être au plus {max}',
  },
  validation_must_be_whole_number: {
    en: 'Must be a whole number',
    fr: 'Doit être un nombre entier',
  },
  validation_max_decimals: {
    en: 'Must have at most {count} decimal place | Must have at most {count} decimal places',
    fr: 'Doit avoir maximum {count} décimale | Doit avoir maximum {count} décimales',
  },
  logo_alt: {
    en: 'Logo %institution%',
    fr: 'Logo %institution%',
  },
  app_document_title: {
    en: '%institution% CO₂ Calculator',
    fr: 'Calculateur CO₂ %institution_fr_de%',
  },
  calculator_title: {
    en: 'CO₂ Calculator',
    fr: 'Calculateur CO₂',
  },
  home: {
    en: 'Home',
    fr: 'Home',
  },
  module: {
    en: 'Module',
    fr: 'Module',
  },
  'module-results': {
    en: 'Module results',
    fr: 'Résultats du module',
  },
  results: {
    en: 'Results',
    fr: 'Résultats',
  },
  simulations: {
    en: 'Simulations',
    fr: 'Simulations',
  },
  'project-planner': {
    en: 'Project Planner',
    fr: 'Planificateur de projet',
  },
  'simulation-explore': {
    en: 'CO₂ Explorer',
    fr: 'Explorateur CO₂',
  },
  'simulation-edit': {
    en: 'Edit simulation',
    fr: 'Modifier la simulation',
  },
  documentation: {
    en: 'Documentation',
    fr: 'Documentation',
  },
  module_documentation_title: {
    en: 'For more information',
    fr: "Pour plus d'information",
  },
  logout: {
    en: 'Logout',
    fr: 'Se déconnecter',
  },
  tco2eq: {
    en: 't CO₂-eq',
    fr: 't CO₂-eq',
  },
  info_with_link: {
    en: '<span>For more information, visit <a href="{url}" target="_blank">{linkText}</a>.</span>',
    fr: '<span>Pour plus d\'informations, visitez <a href="{url}" target="_blank">{linkText}</a>.</span>',
  },
  documentation_link: {
    en: 'Documentation and resources',
    fr: 'Documentation et ressources',
  },
  contact: {
    en: 'Contact',
    fr: 'Contact',
  },
  unit_carbon_footprint_title: {
    en: 'Unit carbon footprint',
    fr: "Empreinte carbone de l'unité",
  },
  common_this_item: {
    en: 'this item',
    fr: 'cet élément',
  },
  module_total_result_title: {
    en: ({ named }) => {
      if (named('type') === MODULES.Headcount) {
        return 'Total FTE';
      }
      if (named('typeI18n')) {
        return `Total ${named('typeI18n')} carbon footprint`;
      }
      return 'Total carbon footprint';
    },
    fr: ({ named }) => {
      if (named('type') === MODULES.Headcount) {
        return 'Total EPT';
      }
      if (named('typeI18n')) {
        return `Empreinte carbone ${named('typeI18n')}`;
      }
      return 'Empreinte carbone totale';
    },
  },
  module_total_result_title_unit: {
    en: ({ named }) => {
      if (named('type') === MODULES.Headcount) {
        return 'FTE';
      }
      return 't CO₂-eq';
    },
    fr: ({ named }) => {
      if (named('type') === MODULES.Headcount) {
        return 'EPT';
      }
      return 't CO₂-eq';
    },
  },
  module_total_result_placeholder: {
    en: 'Validate to see the results.',
    fr: 'Validez pour voir les résultats.',
  },
  module_status_validated: {
    en: 'Validated',
    fr: 'Validé',
  },
  module_status_in_progress: {
    en: 'In progress',
    fr: 'En cours',
  },
  module_status_not_started: {
    en: 'Not started',
    fr: 'Non commencé',
  },
  common_filter_all: {
    en: 'All',
    fr: 'Tous',
  },
  common_filter_yes: {
    en: 'Yes',
    fr: 'Oui',
  },
  common_filter_no: {
    en: 'No',
    fr: 'Non',
  },
  common_filter_complete: {
    en: 'Complete',
    fr: 'Complet',
  },
  common_filter_incomplete: {
    en: 'Incomplete',
    fr: 'Incomplet',
  },
  common_disabled: {
    en: 'Disabled',
    fr: 'Désactivé',
  },
  all_modules_disabled_title: {
    en: 'All modules are disabled',
    fr: 'Tous les modules sont désactivés',
  },
  all_modules_disabled_description: {
    en: 'No modules are currently enabled for this year. Please contact your administrator to enable modules.',
    fr: "Aucun module n'est actuellement activé pour cette année. Veuillez contacter votre administrateur pour activer les modules.",
  },
  module_disabled_title: {
    en: 'Module disabled',
    fr: 'Module désactivé',
  },
  module_disabled_description: {
    en: 'This module is not currently enabled. Please select another module from the timeline.',
    fr: "Ce module n'est pas actuellement activé. Veuillez sélectionner un autre module dans la chronologie.",
  },
  back_to_timeline: {
    en: 'Back to timeline',
    fr: 'Retour à la chronologie',
  },
  module_disabled: {
    en: 'Module is disabled',
    fr: 'Module désactivé',
  },
  common_filters_search_label: {
    en: 'Search',
    fr: 'Rechercher',
  },
  common_search_placeholder: {
    en: 'Search rows',
    fr: 'Rechercher dans le tableau',
  },
  common_show_all_rows: {
    en: 'View full table',
    fr: 'Voir tout',
  },
  common_export_as_pdf: {
    en: 'Export as PDF',
    fr: 'Exporter en PDF',
  },
  common_upload_csv: {
    en: 'Upload CSV',
    fr: 'Importer CSV',
  },
  common_download_as_png: {
    en: 'PNG',
    fr: 'PNG',
  },
  common_download_as_csv: {
    en: 'CSV',
    fr: 'CSV',
  },
  csv_header_category: {
    en: 'category',
    fr: 'catégorie',
  },
  csv_header_subcategory: {
    en: 'subcategory',
    fr: 'sous-catégorie',
  },
  csv_header_subcategory_2: {
    en: 'subcategory 2',
    fr: 'sous-catégorie 2',
  },
  csv_header_co2: {
    en: 'co2 (t CO₂-eq)',
    fr: 'co2 (t CO₂-eq)',
  },
  common_download_csv_template: {
    en: 'Download CSV template',
    fr: 'Télécharger le modèle CSV',
  },
  common_upload_csv_mock: {
    en: 'CSV upload coming soon (mocked UI only)',
    fr: 'Import CSV à venir (interface simulée)',
  },
  common_download_csv_template_started: {
    en: 'CSV template download',
    fr: 'Téléchargement du modèle CSV',
  },
  common_download_failed: {
    en: 'Download of {filename} failed',
    fr: 'Le téléchargement de {filename} a échoué',
  },
  common_export_as_csv: {
    en: 'Export as CSV',
    fr: 'Exporter en CSV',
  },
  home_btn: {
    en: 'Home',
    fr: 'Accueil',
  },
  documentation_button_label: {
    en: 'Documentation',
    fr: 'Documentation',
  },
  documentation_backoffice_button_label: {
    en: 'Back-office guidance',
    fr: 'Back-office guide',
  },
  documentation_dev_button_label: {
    en: 'Developer documentation',
    fr: 'Documentation développeur·euse',
  },
  common_add_button: {
    en: 'Add',
    fr: 'Ajouter',
  },
  common_update_button: {
    en: 'Update',
    fr: 'Mettre à jour',
  },
  common_add_with_note_button: {
    en: 'Add with note',
    fr: 'Ajouter avec note',
  },
  common_comment_entry_title: {
    en: 'Comment entry',
    fr: "Commenter l'entrée",
  },
  common_edit_comment_title: {
    en: 'Edit comment',
    fr: 'Modifier le commentaire',
  },
  common_comment_placeholder: {
    en: 'Comment...',
    fr: 'Commentaire...',
  },
  common_note_hint: {
    en: "*The note is personal and won't be shared with anyone outside the unit",
    fr: "*La note est personnelle et ne sera partagée avec personne en dehors de l'unité",
  },
  common_save_error: {
    en: 'Failed to save. Please try again.',
    fr: 'Échec de la sauvegarde. Veuillez réessayer.',
  },
  common_post_create_refresh_error: {
    en: 'Item added, but some data may be out of date. Please refresh the page.',
    fr: 'Élément ajouté, mais certaines données peuvent être obsolètes. Veuillez rafraîchir la page.',
  },
  common_actions: {
    en: 'Actions',
    fr: 'Actions',
  },
  common_validate: {
    en: 'Validate module',
    fr: 'Valider le module',
  },
  common_validate_short: {
    en: 'Validate',
    fr: 'Valider',
  },
  common_or: {
    en: 'or',
    fr: 'ou',
  },
  common_unvalidate: {
    en: 'Edit module',
    fr: 'Éditer le module',
  },
  common_unvalidate_short: {
    en: 'Edit',
    fr: 'Éditer',
  },
  common_delete_dialog_title: {
    en: 'Delete {item}',
    fr: 'Supprimer {item}',
  },
  common_delete_dialog_description: {
    en: 'Are you sure you want to delete {item}? This action cannot be undone.',
    fr: 'Êtes-vous sûr de vouloir supprimer {item} ? Cette action est irréversible.',
  },
  common_edit_dialog_title: {
    en: 'Edit {item}',
    fr: 'Éditer {item}',
  },
  common_delete: {
    en: 'Delete',
    fr: 'Supprimer',
  },
  common_cancel: {
    en: 'Cancel',
    fr: 'Annuler',
  },
  common_confirm: {
    en: 'Confirm',
    fr: 'Confirmer',
  },
  common_save: {
    en: 'Save',
    fr: 'Enregistrer',
  },
  common_add: {
    en: 'Add',
    fr: 'Ajouter',
  },
  common_edit: {
    en: 'Edit',
    fr: 'Modifier',
  },
  common_comment: {
    en: 'Comment',
    fr: 'Commenter',
  },
  common_duplicate: {
    en: 'Duplicate',
    fr: 'Dupliquer',
  },
  common_view_only: {
    en: 'View only',
    fr: 'Lecture seule',
  },
  module_submodule_inputs_deactivated_notice: {
    en: 'Data entry for this section has been deactivated by the administrator.',
    fr: "La saisie de données pour cette section a été désactivée par l'administrateur.",
  },
  common_mandatory: {
    en: 'Mandatory',
    fr: 'Obligatoire',
  },
  header_backoffice_documentation_link: {
    en: '%backoffice_doc_url%',
    fr: '%backoffice_doc_url%',
  },
  header_user_documentation_link: {
    en: '%user_doc_url%',
    fr: '%user_doc_url%fr/',
  },
  csv_no_files_uploaded: {
    en: 'No files uploaded',
    fr: 'Aucun fichier téléchargé',
  },
  csv_sync_starting: {
    en: 'Starting CSV sync...',
    fr: 'Démarrage de la synchronisation CSV...',
  },
  csv_sync_completed: {
    en: 'CSV sync completed.',
    fr: 'Synchronisation CSV terminée.',
  },
  csv_sync_completed_with_errors: {
    en: 'CSV sync completed with {count} row error(s).',
    fr: 'Synchronisation CSV terminée avec {count} erreur(s) de ligne.',
  },
  csv_sync_completed_with_warnings: {
    en: 'CSV sync completed with {count} warning(s).',
    fr: 'Synchronisation CSV terminée avec {count} avertissement(s).',
  },
  csv_sync_warnings_caption: {
    en: 'Processed {processed} rows with {skipped} warnings',
    fr: '{processed} lignes traitées avec {skipped} avertissements',
  },
  csv_sync_success_caption: {
    en: 'Processed {processed} rows successfully',
    fr: '{processed} lignes traitées avec succès',
  },
  csv_sync_failed: {
    en: 'CSV sync failed. Please check the logs for details.',
    fr: 'La synchronisation CSV a échoué. Veuillez vérifier les journaux pour plus de détails.',
  },
  close_error_details: {
    en: 'Close error details',
    fr: "Fermer les détails de l'erreur",
  },
  csv_sync_row_error: {
    en: 'Row {row}: {reason}',
    fr: 'Ligne {row} : {reason}',
  },
  csv_sync_and_more_errors: {
    en: '... and {count} more error(s)',
    fr: '... et {count} autre(s) erreur(s)',
  },
  csv_sync_connection_lost: {
    en: 'Connection to sync job lost. Please refresh to check status.',
    fr: 'Connexion au job de synchronisation perdue. Veuillez rafraîchir pour vérifier le statut.',
  },
  csv_sync_initiated: {
    en: 'Data upload in progress...',
    fr: 'Importation des données en cours...',
  },
  csv_sync_failed_to_initiate: {
    en: 'Failed to initiate sync',
    fr: "Échec de l'initialisation de la synchronisation",
  },
  common_no_items: {
    en: 'No items',
    fr: 'Aucun élément',
  },
  common_no_data_available: {
    en: 'No data available',
    fr: 'Aucune donnée disponible',
  },
  common_new: {
    en: 'New',
    fr: 'Nouveau',
  },
  common_ask_head_of_unit: {
    en: 'This module has been validate by your head of unit. Ask them to switch it to "Edition mode" to add your data. ',
    fr: 'Ce module a été validé par votre responsable d\'unité. Demandez-lui ou elle de le passer en "mode Édition" pour pouvoir saisir vos données. ',
  },
  common_request_edit: {
    en: 'Request edit mode',
    fr: 'Débloquer la saisie',
  },
  validation_required: {
    en: 'Required',
    fr: 'Obligatoire',
  },
  date_format_placeholder: {
    en: 'YYYY/MM/DD',
    fr: 'AAAA/MM/JJ',
  },
  validation_invalid_date_format: {
    en: 'Invalid date format, expected YYYY/MM/DD',
    fr: 'Format de date invalide, attendu AAAA/MM/JJ',
  },
  validation_invalid_date: {
    en: 'Invalid date',
    fr: 'Date invalide',
  },
  validation_number_required: {
    en: 'Number required',
    fr: 'Nombre requis',
  },
  validation_number_format: {
    en: 'Please use a dot as the decimal separator (e.g. 4242424.2424)',
    fr: 'Veuillez utiliser un point comme séparateur décimal (ex. 4242424.2424)',
  },
  validation_use_dot_not_comma: {
    en: 'Use a dot (.) not a comma (,) — e.g. 42.45',
    fr: 'Utilisez un point (.) et non une virgule (,) — ex. 42.45',
  },
  validation_must_be_non_negative: {
    en: 'Must be >= 0',
    fr: 'Doit être >= 0',
  },
  validation_max_hours_per_week: {
    en: 'Max usages 168 hrs/wk',
    fr: 'Utilisations maximum 168 h/sem',
  },
  validation_must_be_at_least_one: {
    en: 'Must be at least 1',
    fr: 'Doit être au moins 1',
  },
  validation_save_failed: {
    en: 'Save failed',
    fr: "Échec de l'enregistrement",
  },
  carbon_footprint_title: {
    en: '{module} carbon footprint',
    fr: '{module} empreinte carbone ',
  },
  'carbon_footprint_title_professional-travel': {
    en: 'Professional travel carbon footprint',
    fr: 'Empreinte carbone des voyages professionnels',
  },
  'carbon_footprint_title_process-emissions': {
    en: 'Process emissions carbon footprint',
    fr: 'Empreinte carbone des émissions de procédés',
  },
  carbon_footprint_title_equipment: {
    en: 'Equipment usage carbon footprint',
    fr: "Empreinte carbone liée à l'utilisation des équipements",
  },
  carbon_footprint_title_purchase: {
    en: 'Purchases carbon footprint',
    fr: 'Empreinte carbone des achats',
  },
  carbon_footprint_title_buildings: {
    en: 'Buildings carbon footprint',
    fr: 'Empreinte carbone des bâtiments',
  },
  'carbon_footprint_title_external-cloud-and-ai': {
    en: 'External clouds & AI usage carbon footprint',
    fr: "Empreinte carbone liée à l'utilisation des clouds externes et de l'IA",
  },
  'carbon_footprint_title_research-facilities': {
    en: 'Research facilities usage carbon footprint',
    fr: "Empreinte carbone liée à l'utilisation des infrastructures de recherche",
  },
  'carbon_footprint_subtitle_research-facilities': {
    en: 'The use of a research infrastructure makes it possible to share equipment, space, and energy consumption. This avoids duplicating the same facilities in each laboratory and therefore helps reduce emissions.',
    fr: "L'utilisation d'une infrastructure de recherche permet de partager les équipements, les espaces et la consommation d'énergie. Cela évite de reproduire les mêmes installations dans chaque laboratoire et contribue ainsi à réduire les émissions.",
  },
  headcount_fte: {
    en: 'FTE',
    fr: 'EPT',
  },
  database_unavailable_notice: {
    en: 'The database is temporarily unavailable. Your changes were not saved. Please try again in a few moments.',
    fr: 'La base de données est momentanément indisponible. Vos modifications ne sont pas enregistrées. Réessayez dans quelques instants.',
  },
  outage_unknown_notice: {
    en: 'The server did not answer. Your changes were not saved. Please try again in a few moments.',
    fr: "Le serveur n'a pas répondu. Vos modifications ne sont pas enregistrées. Réessayez dans quelques instants.",
  },
  outage_title: {
    en: 'Temporarily unavailable',
    fr: 'Momentanément indisponible',
  },
  outage_message: {
    en: 'This page tries again every 30 seconds. What you typed stays on the page behind this message.',
    fr: 'Cette page réessaie toutes les 30 secondes. Ce que vous avez saisi reste sur la page derrière ce message.',
  },
  outage_retry: {
    en: 'Try again',
    fr: 'Réessayer',
  },
  load_failed_retry: {
    en: 'This data could not be loaded. Reload the page to try again.',
    fr: 'Impossible de charger ces données. Rechargez la page pour réessayer.',
  },
  http_error_occurred: {
    en: 'An error occurred: {status} {text}',
    fr: 'Une erreur est survenue : {status} {text}',
  },
  rows_per_page: {
    en: 'Records per page',
    fr: 'Entrées par page',
  },
  new_version_available: {
    en: 'A new version is available. Reload to continue.',
    fr: 'Une nouvelle version est disponible. Rechargez pour continuer.',
  },
  reload: {
    en: 'Reload',
    fr: 'Recharger',
  },
  later: {
    en: 'Later',
    fr: 'Plus tard',
  },
  module_options_load_error: {
    en: 'Options could not be loaded. Try again later.',
    fr: 'Impossible de charger les options. Réessayez plus tard.',
  },
  common_type_to_search: {
    en: 'Type at least 2 characters to search',
    fr: 'Tapez au moins 2 caractères pour rechercher',
  },
  common_no_search_results: {
    en: 'No matching options',
    fr: 'Aucune option correspondante',
  },
};
