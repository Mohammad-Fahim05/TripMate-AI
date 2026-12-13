import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  fetchCurrentUser,
  loginUser,
  logoutUser,
  signupUser,
} from "../services/api";
import type { LoginPayload, SignupPayload, UserPublic } from "../types/trip";

export function useAuth() {
  const queryClient = useQueryClient();

  const userQuery = useQuery<UserPublic | null, Error>({
    queryKey: ["auth-user"],
    queryFn: fetchCurrentUser,
    retry: false,
  });

  const signupMutation = useMutation<UserPublic, Error, SignupPayload>({
    mutationFn: signupUser,
    onSuccess: (user) => {
      queryClient.setQueryData(["auth-user"], user);
      void queryClient.invalidateQueries({ queryKey: ["session-plans"] });
    },
  });

  const loginMutation = useMutation<UserPublic, Error, LoginPayload>({
    mutationFn: loginUser,
    onSuccess: (user) => {
      queryClient.setQueryData(["auth-user"], user);
      void queryClient.invalidateQueries({ queryKey: ["session-plans"] });
    },
  });

  const logoutMutation = useMutation<void, Error, void>({
    mutationFn: logoutUser,
    onSuccess: () => {
      queryClient.setQueryData(["auth-user"], null);
      queryClient.setQueryData(["session-plans"], []);
      void queryClient.invalidateQueries({ queryKey: ["session-plans"] });
      queryClient.removeQueries({ queryKey: ["trip-plan"] });
    },
  });

  return {
    user: userQuery.data ?? null,
    isLoadingUser: userQuery.isLoading,
    signupMutation,
    loginMutation,
    logoutMutation,
  };
}
