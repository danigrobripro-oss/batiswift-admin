/* Déconnexion BFF : ne redirige qu'après confirmation HTTP du serveur. */
(function (global) {
  global.showAdminLogoutMessage = function (element, message, failed) {
    element.hidden = false;
    element.textContent = message;
    element.dataset.error = String(failed);
  };

  global.requestAdminLogout = async function ({
    apiUrl,
    setMessage,
    navigate,
    fetchImpl = global.fetch.bind(global),
  }) {
    try {
      const csrfResponse = await fetchImpl(`${apiUrl}/auth/csrf`, {
        credentials: 'include',
        cache: 'no-store',
      });
      if (!csrfResponse.ok) {
        throw new Error(`Jeton CSRF refusé (HTTP ${csrfResponse.status}).`);
      }
      const { token } = await csrfResponse.json();
      if (!token) throw new Error('Jeton CSRF absent de la réponse.');

      const logoutResponse = await fetchImpl(`${apiUrl}/auth/logout`, {
        method: 'POST',
        credentials: 'include',
        cache: 'no-store',
        headers: { 'X-CSRF-Token': token },
      });
      if (!logoutResponse.ok) {
        throw new Error(`Déconnexion refusée (HTTP ${logoutResponse.status}).`);
      }

      setMessage('Déconnexion confirmée par le serveur.', false);
      navigate(`${apiUrl}/auth/login`);
      return true;
    } catch (error) {
      const detail = error instanceof Error ? error.message : 'Erreur réseau inconnue.';
      setMessage(`Déconnexion non confirmée. ${detail}`, true);
      return false;
    }
  };
})(window);
