import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AuthForm } from "@/components/auth-form";
import { ApiError } from "@/lib/api";

describe("AuthForm", () => {
  it("submits email and password on sign-in", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<AuthForm mode="login" onSubmit={onSubmit} />);
    await userEvent.type(screen.getByLabelText("Email"), "owner@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "a-long-passphrase");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(onSubmit).toHaveBeenCalledWith({
      email: "owner@example.com",
      password: "a-long-passphrase",
      displayName: "",
    });
  });

  it("validates name and password length during setup without calling the API", async () => {
    const onSubmit = vi.fn();
    render(<AuthForm mode="setup" onSubmit={onSubmit} />);
    await userEvent.type(screen.getByLabelText("Email"), "owner@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Create owner account" }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByText("Tell JARVIS what to call you.")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toHaveAttribute("aria-invalid", "true");
  });

  it("shows server errors with the request reference", async () => {
    const onSubmit = vi.fn().mockRejectedValue(
      new ApiError({
        type: "x/invalid-credentials",
        title: "Invalid email or password",
        status: 401,
        detail: "Invalid email or password",
        request_id: "req-9",
      }),
    );
    render(<AuthForm mode="login" onSubmit={onSubmit} />);
    await userEvent.type(screen.getByLabelText("Email"), "owner@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "wrong-passphrase");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Invalid email or password");
    expect(alert).toHaveTextContent("Ref req-9");
  });
});
