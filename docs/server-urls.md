### **xPression 23.4 SP1 Upgrade — DEV & TEST Server / URL Reference**

### **DEV Environment**

**Servers**

| **Server**                                     | **Role**                                                                       | **Notes**                                                                   |
| ---------------------------------------------- | ------------------------------------------------------------------------------ | --------------------------------------------------------------------------- |
| `devxpression03.aaalife.com` (`10.100.177.50`) | **xPression 23.4 SP1 App Server** (Open Liberty 25.0.0.12 + IBM Semeru JDK 21) | Primary DEV runtime (handles both interactive and batch)                    |
| `devxpression01.aaalife.com`                   | Legacy xPression 4.6 Server (JBoss)                                            | Shut down Dec 7 (being retired)                                             |
| `devsql28.aaalife.com` (port `1433`)           | SQL Server — Repository DB (`xpresscr`)                                        | DEV Content Repository database                                             |
| `devpfish02` (`\\devpfish02\data\`)            | PFISH File Server                                                              | Batch input (`Input\`), archive (`Archive\`), and output (`Output\`) shares |
| `prdxprjmp04`                                  | Jumpbox / Designer Workstation                                                 | Used for xDesign / xWord Designer testing                                   |

**DEV URLs**

- **Direct server (Liberty HTTPS, port 9443):**
  - xAdmin: https://devxpression03.aaalife.com:9443/xAdmin
  - xDashboard: https://devxpression03.aaalife.com:9443/xDashboard
  - xResponse: https://devxpression03.aaalife.com:9443/xResponse
  - xRevise: https://devxpression03.aaalife.com:9443/xRevise
- **VIP / DNS URLs:**
  - xAdmin (Interactive): https://devxpressioninteractive.aaalife.com/xAdmin
  - xAdmin (Batch): https://devxpressionbatch.aaalife.com/xAdmin/login.jsp
  - xDashboard (Interactive): https://devxpressioninteractive.aaalife.com/xDashboard
  - xDashboard (Batch): https://devxpressionbatch.aaalife.com/xDashboard
  - xResponse (Interactive): https://devxpressioninteractive.aaalife.com/xResponse
  - xResponse (Batch): https://devxpressionbatch.aaalife.com/xResponse
