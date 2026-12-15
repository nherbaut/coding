// Proxies and sign-in pages need not return JSON, even for JSON save requests.
export async function readCodebookResponse(response) {
  const authenticationRequired = response.redirected || response.status === 401;
  const failure = (message) => Object.assign(new Error(message), {
    status: response.status,
    authenticationRequired,
  });
  const status = `HTTP ${response.status}`;
  let message = `The server returned an invalid response (${status}); saving could not be confirmed.`;
  if (authenticationRequired)
    message = `Sign-in or study access needs to be renewed (${status}). Sign in in another tab, then retry saving here.`;
  else if (response.status === 403)
    message = `The server refused the request (${status}). A security check or access restriction may have blocked it. Download the draft and contact the study administrator.`;
  else if (response.status === 413)
    message = `The codebook exceeds the server's request-size limit (${status}). Download the draft and contact the study administrator.`;
  else if ([502, 503, 504].includes(response.status))
    message = `The server is temporarily unavailable (${status}); saving could not be confirmed. Retry when the service is available.`;
  else if (!response.ok)
    message = `The request failed (${status}). Check your connection and study access before retrying.`;

  let data;
  try {
    data = JSON.parse(await response.text());
  } catch {
    throw failure(message);
  }
  if (authenticationRequired || !response.ok)
    throw failure(typeof data?.error === "string" && data.error ? data.error : message);
  if (!data || !Number.isInteger(data.revision) || data.codebook?.version !== 1 ||
      !Array.isArray(data.codebook.codes) || !Array.isArray(data.referenced))
    throw failure(message);
  return data;
}
