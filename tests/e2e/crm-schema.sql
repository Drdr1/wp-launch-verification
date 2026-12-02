-- Stand-in for the client's custom CRM (PHP + MySQL on a separate server).
-- Deliberately has no column for the website's token: the bridge must not
-- need a schema change on the CRM side.
CREATE TABLE inquiries (
  id            INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  first_name    VARCHAR(100) NOT NULL DEFAULT '',
  last_name     VARCHAR(100) NOT NULL DEFAULT '',
  email         VARCHAR(190) NOT NULL DEFAULT '',
  phone         VARCHAR(40)  NOT NULL DEFAULT '',
  company       VARCHAR(190) NOT NULL DEFAULT '',
  service       VARCHAR(60)  NOT NULL DEFAULT '',
  notes         TEXT         NULL,
  source_page   VARCHAR(500) NOT NULL DEFAULT '',
  form_name     VARCHAR(40)  NOT NULL DEFAULT '',
  status        ENUM('partial','complete') NOT NULL DEFAULT 'partial',
  assigned_to   VARCHAR(190) NOT NULL DEFAULT '',
  created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Something the website login must never be able to read.
CREATE TABLE clients (
  id   INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(190) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
INSERT INTO clients (name) VALUES ('Existing client');
