# Flask Template

This is an opinionated template for a Flask web application. It includes the necessary structure and functionality to get started with a Flask project.  
The project assumes the app will be used in a single-tenant environment.

## Features

- Authentication handled with Flask-Login and extras (2FA and password-less login) with email/text (with Twilio)
- User management with email-based accounts
- Permission-based access control with easy extendability
- User groups for easy group-based features
- Support for email, text, and in-app notifications
- Database integration using SQLAlchemy (PostgreSQL by default)
- Frontend styled with TailwindCSS 4 and DaisyUI (default themes included)
- Auditing and logging of user actions

## AI Disclaimer

Some of the code in this repository was generated with AI. This includes (non-comprehensively):

- Some portions of this `README.md` file
- Uppy uploader script (`uploader.js`)
- Some portions of the `commands.py` file and supporting items
- Large portions of the `flask_audit.py` extension
- Some portions of the admin page

## More Information

- [Getting Started](docs/getting-started.md) covers cloning, configuring services, and running the application.
- [Developer Guide](docs/developer-guide.md) covers application structure, module development, administration, and the service API.
