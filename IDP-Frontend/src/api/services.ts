import { axiosInstance } from "./axiosInstance";

type CreatedService = {
  id: number;
  name: string;
  runtime: "fastapi";
  context: string;
  namespace: string;
  deployment_name: string;
  service_name: string;
  image: string;
  repository_url: string | null;
  url: string | null;
  status: "Pending";
};

export type TrackedService = {
  id: number;
  name: string;
  repository_url: string | null;
  context: string | null;
  namespace: string | null;
  service_name: string;
  url: string | null;
  status: "Running" | "Pending" | "CrashLoopBackOff" | "Unknown";
  detail: string | null;
  desired_replicas: number | null;
  available_replicas: number | null;
};

export const scaleService = async (serviceId: number, replicas: number) => {
  const { data } = await axiosInstance.patch<{ replicas: number }>(
    `/services/${serviceId}/scale`, { replicas },
  );
  return data;
};

export const listServices = async () => {
  const { data } = await axiosInstance.get<TrackedService[]>("/services");
  return data;
};

const environmentUrl = (serviceId: number) => `/services/${serviceId}/environment-variables`;

export const listEnvironmentVariables = async (serviceId: number, signal: AbortSignal) => {
  const { data } = await axiosInstance.get<{ names: string[] }>(environmentUrl(serviceId), { signal });
  return data.names;
};

export const saveEnvironmentVariable = async (serviceId: number, name: string, value: string) => {
  const { data } = await axiosInstance.patch<{ names: string[] }>(environmentUrl(serviceId), {
    variables: { [name]: value },
  });
  return data.names;
};

export type ContainerLog = {
  pod: string;
  container: string;
  previous: boolean;
  logs: string;
  detail: string | null;
};

export const getServiceLogs = async (serviceId: number, signal: AbortSignal) => {
  const { data } = await axiosInstance.get<ContainerLog[]>(`/services/${serviceId}/logs`, { signal });
  return data;
};

export const createService = async (payload: { name: string; runtime: string; autoscaling?: Scaling | null }) => {
  const { data } = await axiosInstance.post<CreatedService>("/services", payload);
  return data;
};

export const generateService = async (payload: { name: string; runtime: string; autoscaling?: Scaling | null }) => {
  const { data } = await axiosInstance.post("/services/generate", payload);
  return data;
};

export const downloadServiceZip = async (serviceName: string) => {
  const response = await axiosInstance.get(`/services/download/${serviceName}`, {
    responseType: "blob",
  });

  const url = window.URL.createObjectURL(
    new Blob([response.data], { type: "application/zip" })
  );
  const link = document.createElement("a");
  link.href = url;
  link.setAttribute("download", `${serviceName}.zip`);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.URL.revokeObjectURL(url);
};

export type Scaling = { min_replicas: number; max_replicas: number; target_cpu: number };
export async function scalingSettings(id: number, autoscaling?: Scaling | null) {
  const url = "/services/" + id + "/autoscaling";
  const response = autoscaling === undefined
    ? await axiosInstance.get(url)
    : await axiosInstance.put(url, { autoscaling });
  return response.data.autoscaling as Scaling | null;
}
